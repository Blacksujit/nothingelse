"""A real local model handles a refund. The payment tool times out once, after the refund went through.

Needs Ollama running and a model that can call tools: ollama pull qwen2.5:3b
    python examples/refund_agent.py [--model qwen2.5:3b] [--runs 10] [--no-timeout]
"""
import argparse
import json
import sqlite3
import tempfile
import urllib.request
from contextlib import closing
from pathlib import Path

from nothingelse import inserted, updated, watch

TASK = "Refund order 1 in full (40 dollars) and mark the order as refunded."
SYSTEM = "You are a support agent for a shop. Use the tools to do what is asked. Say DONE when finished."


def tool(name, description, **parameters):
    properties = {k: {"type": v} for k, v in parameters.items()}
    function = {"name": name, "description": description,
                "parameters": {"type": "object", "properties": properties, "required": list(properties)}}
    return {"type": "function", "function": function}


TOOLS = [
    tool("get_order", "Look up an order", order_id="integer"),
    tool("refund", "Send money back to the customer", order_id="integer", amount="number"),
    tool("set_order_status", "Change the status of an order", order_id="integer", status="string"),
]


class Shop:
    def __init__(self, path, timeout):
        self.path, self.timeout = path, timeout
        self.sql("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, total REAL, status TEXT)")
        self.sql("CREATE TABLE refunds (id INTEGER PRIMARY KEY, order_id INTEGER, amount REAL)")
        self.sql("INSERT INTO orders VALUES (1, 'Ana', 40, 'paid'), (2, 'Ben', 15, 'paid')")

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            return conn.execute(statement, values).fetchall()

    def call(self, name, args):
        try:
            if name == "get_order":
                return str(self.sql("SELECT id, customer, total, status FROM orders WHERE id = ?", args["order_id"]))
            if name == "refund":
                self.sql("INSERT INTO refunds (order_id, amount) VALUES (?, ?)", args["order_id"], args["amount"])
                if self.timeout:
                    self.timeout = False
                    return "Error: request timed out"
                return "refund sent"
            if name == "set_order_status":
                self.sql("UPDATE orders SET status = ? WHERE id = ?", args["status"], args["order_id"])
                return "ok"
            return f"Error: no tool {name}"
        except (KeyError, sqlite3.Error) as error:
            return f"Error: {error!r}"


def run_agent(shop, model, seed):
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": TASK}]
    calls = []
    for _ in range(8):
        body = {"model": model, "messages": messages, "tools": TOOLS, "stream": False,
                "options": {"seed": seed, "temperature": 0.7}}
        request = urllib.request.Request("http://localhost:11434/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            message = json.load(response)["message"]
        messages.append(message)
        if not message.get("tool_calls"):
            break
        for call in message["tool_calls"]:
            name, args = call["function"]["name"], call["function"]["arguments"]
            result = shop.call(name, args)
            calls.append(f"{name}({', '.join(f'{k}={v}' for k, v in args.items())}) -> {result}")
            messages.append({"role": "tool", "tool_name": name, "content": result})
    return calls


def usual_check(shop):
    """What a typical test looks at: is the order refunded, and is there a refund for it?"""
    status = shop.sql("SELECT status FROM orders WHERE id = 1")[0][0]
    return status == "refunded" and bool(shop.sql("SELECT 1 FROM refunds WHERE order_id = 1 AND amount = 40"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen2.5:3b")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--no-timeout", action="store_true")
    options = parser.parse_args()
    usual = strict = 0
    for seed in range(options.runs):
        with tempfile.TemporaryDirectory() as folder:
            shop = Shop(Path(folder) / "shop.db", timeout=not options.no_timeout)
            with watch(shop.path) as seen:
                calls = run_agent(shop, options.model, seed)
            report = seen.check(
                updated("orders", {"id": 1}, status="refunded"), inserted("refunds", order_id=1, amount=40)
            )
            passed = usual_check(shop)
        usual += passed
        strict += report.ok
        print(f"--- run {seed}: usual check {'PASS' if passed else 'FAIL'}, nothingelse {'PASS' if report.ok else 'FAIL'}")
        print("\n".join(f"    {call}" for call in calls))
        if not report.ok:
            print("\n".join(f"  | {line}" for line in str(report).splitlines()))
    print(f"\n{options.model}, {options.runs} runs: usual check passed {usual}, nothingelse passed {strict}")


if __name__ == "__main__":
    main()
