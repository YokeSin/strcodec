"""Shared, fully deterministic inputs for transform tests and fixture (re)generation.

Everything here is fixed (no timestamps, no machine paths) so that the generated stream.py and rebuild
script are byte-for-byte reproducible across Python versions and machines.

Fixtures (samples/campaign_response.str):
  campaign_response_structure.json      stage 1 output of jython/extract_stream.py (documented API only;
                                        source path / stream id anonymized)
  campaign_response_generated_raw.py    node code in the format of the Modeler GUI copy (Shift+Ctrl+P);
  campaign_response_gui_simulated.py    the same code in the order the GUI copy uses (table before analysis,
                                        type->c50 link first) and with derive_node1/derive_node2 numbered the
                                        other way round - stage 2 must align it by node ID to the same stream.py
  campaign_response_stream_expected.py  expected stream.py      campaign_response_rebuild_expected.py  rebuild script
A real GUI capture can be added as campaign_response_gui_capture.py (picked up by test_gui_import when present).
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))

import transform  # noqa: E402

FIX = HERE / "fixtures"
CFG = {"tool_version": "test"}
HEADER = {"source_path": "C:/x/campaign_response.str", "sha256": "abc", "decoded_at": "now", "tool_version": "test",
          "modeler_version": "19"}
EXPECTED_STREAM = FIX / "campaign_response_stream_expected.py"
EXPECTED_REBUILD = FIX / "campaign_response_rebuild_expected.py"
GUI_SIMULATED = FIX / "campaign_response_gui_simulated.py"
GUI_CAPTURE = FIX / "campaign_response_gui_capture.py"


def raw() -> str:
    return (FIX / "campaign_response_generated_raw.py").read_text(encoding="utf-8-sig")


def gui_simulated() -> str:
    return GUI_SIMULATED.read_text(encoding="utf-8-sig")


def structure() -> dict:
    return json.loads((FIX / "campaign_response_structure.json").read_text(encoding="utf-8-sig"))


def prelude() -> str:
    return (TOOL / "jython" / "rebuild_prelude.py").read_text(encoding="utf-8")


def ctx(**kw) -> "transform.RebuildContext":
    base = dict(stem="campaign_response", source_path="C:/x/campaign_response.str",
                base_dir="C:/x/campaign_response.strcode", out_str="C:/x/campaign_response_rebuilt.str",
                result_json="C:/x/r.json", prelude=prelude(),
                expected_nodes=8, expected_links=7, source_vars=["variablefile_node1"])
    base.update(kw)
    return transform.RebuildContext(**base)


def stage2(code: str, struct: dict | None = None) -> tuple[str, dict, list]:
    """The CPython part of decode stage 2: GUI code + structure.json -> (stream.py, structure with modified_props, notes)."""
    s = copy.deepcopy(struct or structure())
    aligned, notes = transform.apply_gui_code(code, s, "campaign_response.str")
    return transform.normalize(aligned, s, CFG, HEADER), s, notes


def normalized() -> str:
    return stage2(raw())[0]


def rebuilt(**kw) -> tuple[str, list[str]]:
    return transform.build_rebuild(normalized(), ctx(**kw))
