import json
import subprocess
import sys

import pytest

from finance_mcp.server import SUPPORTED, call_tool, handle, tool_list


def rpc(method, params=None, id_=1):
    m = {"jsonrpc": "2.0", "id": id_, "method": method}
    if params is not None:
        m["params"] = params
    return handle(m)


def call(name, args):
    return rpc("tools/call", {"name": name, "arguments": args})["result"]


def test_initialize_negotiates_known_and_unknown_versions():
    assert rpc("initialize", {"protocolVersion": "2025-03-26"})["result"]["protocolVersion"] == "2025-03-26"
    assert rpc("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == SUPPORTED[0]
    r = rpc("initialize", {})["result"]
    assert r["serverInfo"]["name"] == "finance-mcp" and "tools" in r["capabilities"]


def test_notifications_get_no_answer():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_ping_and_unknown_method():
    assert rpc("ping")["result"] == {}
    assert rpc("server/discover")["error"]["code"] == -32601


def test_tools_list_shape():
    tools = rpc("tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == ["pmt", "loan_schedule", "fv", "npv", "irr", "allocate", "vat", "day_count", "accrued_interest"]
    for t in tools:
        assert t["inputSchema"]["type"] == "object" and t["inputSchema"]["additionalProperties"] is False
        assert t["annotations"]["readOnlyHint"] is True and t["description"]
        assert set(t["inputSchema"]["required"]) <= set(t["inputSchema"]["properties"])
    assert len(tool_list()) == 9


def test_call_returns_text_and_structured_content():
    r = call("vat", {"amount": "119", "rate_pct": 19, "mode": "gross"})
    assert r["isError"] is False
    assert json.loads(r["content"][0]["text"]) == r["structuredContent"] == {"net": "100.00", "vat": "19.00", "gross": "119.00"}


def test_numbers_may_be_strings_ints_or_floats():
    for amount in ("100", 100, 100.0):
        assert call("vat", {"amount": amount, "rate_pct": 20})["structuredContent"]["gross"] == "120.00"


def test_float_precision_is_not_invented():
    assert call("vat", {"amount": 0.1, "rate_pct": 0})["structuredContent"]["net"] == "0.10"


@pytest.mark.parametrize("name,args,msg", [
    ("pmt", {"principal": "abc", "periods": 12}, "not a number"),
    ("pmt", {"periods": 12}, "missing argument: principal"),
    ("pmt", {"principal": 1, "periods": 0}, "between 1 and"),
    ("pmt", {"principal": 1, "periods": 1.5}, "whole number"),
    ("pmt", {"principal": True, "periods": 12}, "number or a numeric string"),
    ("pmt", {"principal": "NaN", "periods": 12}, "finite"),
    ("pmt", {"principal": "1e400", "periods": 12}, "out of range"),
    ("pmt", {"principal": "9" * 60, "periods": 12}, "too long"),
    ("pmt", {"principal": 1, "periods": 12, "bogus": 1}, "unknown argument"),
    ("npv", {"rate_pct": -100, "cash_flows": [1]}, "at least"),
    ("npv", {"rate_pct": 5, "cash_flows": "x"}, "list of"),
    ("irr", {"cash_flows": [1, 2]}, "positive and one negative"),
    ("irr", {"cash_flows": [-1]}, "list of"),
    ("allocate", {"amount": 5, "weights": [0]}, "not all zero"),
    ("vat", {"amount": 1, "rate_pct": 5, "mode": "x"}, "mode"),
    ("loan_schedule", {"principal": -5, "periods": 12}, "positive"),
])
def test_bad_arguments_are_tool_errors_not_protocol_errors(name, args, msg):
    r = call(name, args)
    assert r["isError"] is True and msg in r["content"][0]["text"]


def test_unknown_tool_and_bad_params():
    assert rpc("tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert rpc("tools/call", {})["error"]["code"] == -32602
    assert rpc("tools/call", {"name": "pmt", "arguments": [1]})["error"]["code"] == -32602
    assert handle({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]})["error"]["code"] == -32602


def test_invalid_requests():
    assert handle({"id": 1, "method": "ping"})["error"]["code"] == -32600
    assert handle({"jsonrpc": "2.0", "id": True, "method": "ping"})["error"]["code"] == -32600
    assert handle([1])["error"]["code"] == -32600
    assert handle({"jsonrpc": "2.0", "id": 3, "result": {}}) is None  # a stray response is ignored


def test_arguments_may_be_omitted_for_defaults():
    with pytest.raises(KeyError):
        call_tool("nope", {})
    assert call_tool("pmt", {"principal": 1200, "periods": 12})["isError"] is False


def test_loan_schedule_truncation_flag():
    r = call("loan_schedule", {"principal": 1000, "annual_rate_pct": 5, "periods": 24, "max_rows": 5})["structuredContent"]
    assert len(r["schedule"]) == 5 and r["schedule_truncated"] is True and r["periods"] == 24
    r = call("loan_schedule", {"principal": 1000, "annual_rate_pct": 5, "periods": 4, "max_rows": 12})["structuredContent"]
    assert r["schedule_truncated"] is False and r["schedule"][-1]["balance"] == "0.00"


def test_pmt_balloon_lowers_the_payment():
    plain = call("pmt", {"principal": 10000, "annual_rate_pct": 6, "periods": 12})["structuredContent"]["payment"]
    balloon = call("pmt", {"principal": 10000, "annual_rate_pct": 6, "periods": 12, "future_value": 5000})["structuredContent"]["payment"]
    assert float(balloon) < float(plain)


def test_fv_of_regular_savings():
    assert call("fv", {"annual_rate_pct": 12, "periods": 12, "payment": 100})["structuredContent"]["future_value"] == "1268.25"


def test_stdio_end_to_end_survives_garbage():
    lines = [
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}',
        "not json at all",
        "[1,2,3]",
        '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"pmt","arguments":{"principal":"10000","annual_rate_pct":"6","periods":12}}}',
        "",
        '{"jsonrpc":"2.0","id":3,"method":"nope"}',
        '{"jsonrpc":"2.0","id":4,"method":"ping"}',
    ]
    p = subprocess.run([sys.executable, "-m", "finance_mcp"], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=30,
                       env={"PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parent.parent / "src"), "PATH": ""})
    out = [json.loads(x) for x in p.stdout.splitlines()]
    assert p.returncode == 0
    assert [o.get("id") for o in out] == [1, None, None, 2, 3, 4]
    assert out[1]["error"]["code"] == -32700 and out[2]["error"]["code"] == -32600
    assert out[3]["result"]["structuredContent"]["payment"] == "860.66"
    assert out[4]["error"]["code"] == -32601 and out[5]["result"] == {}


def test_cli_helpers(capsys):
    from finance_mcp.server import main

    assert main(["tools"]) == 0 and "loan_schedule:" in capsys.readouterr().out
    assert main(["call", "vat", '{"amount":"119","rate_pct":19,"mode":"gross"}']) == 0
    assert json.loads(capsys.readouterr().out)["net"] == "100.00"
    assert main(["call", "vat", '{"amount":"x","rate_pct":19}']) == 1
    assert "not a number" in capsys.readouterr().out
    assert main(["call", "nope", "{}"]) == 2 and main(["call", "vat", "{"]) == 2 and main(["call", "vat"]) == 2 and main(["--bogus"]) == 2
    assert main(["--version"]) == 0 and main(["--help"]) == 0
