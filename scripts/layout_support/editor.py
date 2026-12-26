"""Operate exclusively on a new, local, headless file project belonging to this trial."""
from __future__ import annotations

from pathlib import Path
from contextlib import contextmanager
import tempfile
import time

from eda_invoke import call_cli_json, compose_script, invoke_editor


BRIDGES = Path(__file__).resolve().parents[1] / "eda"


class EditorError(ValueError):
    """Session/transport failure. Do not retry an edit or continue issuing writes."""


def check(condition, message):
    if not condition:
        raise EditorError(str(message))


def call(binary, *args, timeout=60):
    rc, result = call_cli_json(binary, list(args), timeout=timeout)
    check(not rc and result.get("ok") is True, result.get("error") or "Editor CLI failed")
    return result["value"]


def sessions(binary):
    items = call(binary, "session", "list", timeout=30)
    check(isinstance(items, list), "Could not verify editor sessions")
    active = {}
    for item in items:
        check(isinstance(item, dict), "Invalid editor session description")
        if item.get("status") == "closed":
            continue
        sid = item.get("sessionId")
        check(isinstance(sid, str) and sid.strip() and sid not in active, "Ambiguous editor session ID")
        active[sid] = item
    return active


def same_project(path, index):
    if not path:
        return False
    other = Path(path).resolve()
    # A session path may use an extended Windows prefix, short name or hard link.
    return other == index or (other.is_file() and index.is_file() and other.samefile(index))


def unopened(binary, index):
    for item in sessions(binary).values():
        if same_project(item.get("path"), index):
            raise EditorError("Save and close the source file project before copying")


class CopySession:
    def __init__(self, binary, path, pcb_uuid):
        self.binary, self.index, self.pcb_uuid = binary, path, pcb_uuid
        self.sid = None
        self.scope = None

    def owned(self, items):
        current = items.get(self.sid)
        check(current and current.get("headless") is True and current.get("origin") == "cli"
              and current.get("path") and Path(current["path"]).resolve() == self.index,
              "Trial session no longer identifies the expected CLI copy")
        return current

    def invoke(self, name, var=None, data=None):
        script = BRIDGES / (name + ".js")
        with tempfile.TemporaryDirectory(prefix="pcb_trial_") as td:
            payload = Path(td)/script.name
            payload.write_text(compose_script(script, var, data), "utf-8")
            # Detailed DRC in large or cold copies can outlast the inventory
            # timeout. Increase the request budget, never retry an edit.
            timeout = 180 if name in ("snapshot_pcb", "shorten_trace") else 120
            rc, response = invoke_editor(self.binary, self.sid, payload, script, timeout)
        check(not rc and response.get("ok") is True,
              f"{self.index.parent.parent.name} / {name} failed. {response.get('error') or 'Check the editor.'}")
        value = response.get("value")
        check(isinstance(value, dict), f"No results from {name}")
        return value

    def ready(self):
        # A CLI renderer may start at a splash screen or keep a generic
        # window title. Only the read-only inventory can establish the project.
        start = time.monotonic()
        inventories = 0
        while True:
            item = self.owned(sessions(self.binary))
            elapsed = time.monotonic() - start
            check(elapsed < 180 and inventories < 7, "Project still loading. Check the client before a fresh trial.")
            if item.get("status") == "alive" and (self.index.stem in (item.get("title") or "") or elapsed >= 12):
                inventory = self.invoke("eprj3_project_bootstrap")
                inventories += 1
                if inventory.get("ok") is not False or inventory.get("code") != "PROJECT_LOADING":
                    break
            time.sleep(1)
        project = inventory.get("project") or {}
        check(inventory.get("ok") is True and project.get("name") == self.index.stem and project.get("uuid")
              and [p["uuid"] for p in inventory.get("pcbDocuments", [])] == [self.pcb_uuid],
              "Unexpected project name or PCB inventory")
        self.scope = {"projectId": project["uuid"], "pcbUuid": self.pcb_uuid}
        opened = self.invoke("open_trial_pcb", "__OPEN_TRIAL_PCB__", self.scope)
        check(opened.get("ok") is True and all(opened.get(k) == v for k,v in self.scope.items()),
              "Trial PCB identity changed while opening")

    def capture(self):
        snap = self.invoke("snapshot_pcb", "__LAYOUT_CAPTURE__", self.scope)
        check(snap.get("layoutEvidence", {}).get("pcbUuid") == self.pcb_uuid, "Wrong PCB snapshot")
        return snap

    def edit(self, layout, plan, proposal):
        self.owned(sessions(self.binary))
        net = plan["net"]
        cfg = {**self.scope, "copyName": self.index.stem, "net": net, "layer": plan["layer"],
               "widthMm": plan["widthMm"], "add": proposal["add"], "remove": proposal["remove"],
               "source": [t for t in layout.data["tracks"] if t["net"] == net]}
        if plan.get("mode") == "slide":
            cfg["slide"] = True
        result = self.invoke("shorten_trace", "__TRACE_TRIAL__", cfg)
        if result.get("ok") is True:
            check(all(result.get(k) == v for k,v in self.scope.items()), "Wrong project after edit")
        return result

    @contextmanager
    def open(self):
        prior = sessions(self.binary)
        check(not any(same_project(r.get("path"), self.index) for r in prior.values()),
              "Trial copy is already open")
        value = call(self.binary, "open", "--path", str(self.index), "--headless")
        self.sid = value.get("sessionId")
        check(self.sid and self.sid not in prior and value.get("headless") is True and value.get("path")
              and Path(value["path"]).resolve() == self.index, "Unexpected trial session. Check open projects.")
        original_error = None
        try:
            self.ready()
            yield self
        except Exception as exc:
            original_error = exc
            raise
        finally:
            try:
                active = sessions(self.binary)
                if self.sid in active:
                    self.owned(active)
                    closed = call(self.binary, "session", "close", "--session", self.sid, "--destroy")
                    check(closed.get("status") == "closed", "Confirm the trial copy has closed")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                message = f"{original_error}. " if original_error else ""
                raise EditorError(f"{message}Check session cleanup for {self.index}. {exc}") from exc
