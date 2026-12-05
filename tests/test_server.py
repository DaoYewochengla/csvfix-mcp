"""End-to-end test: talk to the server over real stdio JSON-RPC."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GBK_ROWS = [
    "2026年1月订单明细,,,",
    "编号,客户名称,金额,手机号",
    '001,张三,"￥1,200.50",13800138000',
    '002,李四,"￥980",13900139000',
    "002,李四,￥980,13900139000",
    '003,王五," 1,050 ",13700137000',
    "编号,客户名称,金额,手机号",
    '004,赵六,"￥2,300.00",13600136000',
]


class Client:
    def __init__(self):
        env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
        self.p = subprocess.Popen(
            [sys.executable, "-m", "csvfix_mcp.server"],
            cwd=ROOT, env=env, text=True, encoding="utf-8", bufsize=1,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self._id = 0

    def rpc(self, method, params=None):
        self._id += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._id,
                                       "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def call(self, name, args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})["result"]
        try:
            return r, json.loads(r["content"][0]["text"])
        except json.JSONDecodeError:
            return r, {"text": r["content"][0]["text"]}

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


@pytest.fixture()
def client():
    c = Client()
    yield c
    c.close()


def test_initialize(client):
    r = client.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                  "clientInfo": {"name": "pytest", "version": "1"}})
    assert r["result"]["serverInfo"]["name"] == "csvfix-mcp"
    assert r["result"]["protocolVersion"]


def test_tools_list(client):
    names = [t["name"] for t in client.rpc("tools/list")["result"]["tools"]]
    assert names == ["profile_table", "clean_table", "merge_tables"]


def test_profile_gbk(client, tmp_path):
    p = tmp_path / "订单_gbk.csv"
    p.write_text("\n".join(GBK_ROWS) + "\n", encoding="gbk")
    _, data = client.call("profile_table", {"path": str(p)})
    assert data["encoding"] in ("gbk", "gb18030")
    assert data["rows"] == 5
    assert data["columns"] == 4
    assert any("duplicate" in i for i in data["file_issues"])
    cols = {c["name"]: c for c in data["column_details"]}
    assert cols["编号"]["sample"][0] == "001"           # header row found below the title
    assert cols["金额"]["detected_type"] == "number"


def test_clean_gbk(client, tmp_path):
    p = tmp_path / "订单_gbk.csv"
    p.write_text("\n".join(GBK_ROWS) + "\n", encoding="gbk")
    out = tmp_path / "clean.csv"
    _, data = client.call("clean_table", {"path": str(p), "output": str(out)})
    assert data["rows_out"] == 4
    assert data["duplicates_removed"] == 1
    assert data["column_names"] == ["编号", "客户名称", "金额", "手机号"]
    text = out.read_text(encoding="utf-8-sig")
    assert "001,张三,1200.5,13800138000" in text        # currency + comma stripped, zero kept
    assert "编号,客户名称" not in text.splitlines()[0][1:]  # repeated header gone


def test_merge_dedupes_on_key(client, tmp_path):
    a = tmp_path / "a.csv"
    a.write_text("\n".join(GBK_ROWS) + "\n", encoding="gbk")
    b = tmp_path / "b.csv"
    b.write_text("客户名称,编号,金额,手机号\n钱七,005,880,13500135000\n", encoding="gbk")
    out = tmp_path / "merged.xlsx"
    _, data = client.call("merge_tables", {"paths": [str(a), str(b)],
                                           "output": str(out), "key": "编号"})
    assert data["rows_out"] == 5
    assert data["dedupe_key"] == "编号"
    assert out.exists()


def test_error_is_reported_not_crashed(client, tmp_path):
    r, data = client.call("clean_table", {"path": str(tmp_path / "missing.csv")})
    assert r.get("isError") is True
    assert "FileNotFoundError" in r["content"][0]["text"]
    assert client.rpc("ping")["result"] == {}
