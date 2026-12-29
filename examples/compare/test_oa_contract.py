import pytest
import shop
from openadapt_flow.verifier import Actor, Contract, begin_write, verify_write


# --- what a user writes
def contract(db):
    return Contract.from_dict({
        "schema_version": "openadapt.verify/v1",
        "verifier": {"kind": "surfaces", "surfaces": {
            "order": {"kind": "sql", "sqlite_database": str(db), "sql_query": "SELECT * FROM orders"},
            "refund": {"kind": "sql", "sqlite_database": str(db), "sql_query": "SELECT * FROM refunds"},
        }},
        "effects": [
            {"kind": "record_written", "probe": "surface=order|the order is refunded",
             "match": {"id": {"param": "order"}, "status": {"literal": "refunded"}}, "expected_count": 1},
            {"kind": "record_written", "probe": "surface=refund|one refund is made",
             "match": {"order_id": {"param": "order"}, "amount": {"param": "amount"}},
             "expected_count": 1, "count_new_only": True},
        ],
        "frame": {
            "identity_field": "id",
            "target_fields_by_surface": {"order": ["status"], "refund": ["order_id", "amount"]},
            "database": {
                "dialect": "sqlite",
                "read": {"sqlite_database": str(db)},
                "judged_by": {"orders": "order", "refunds": "refund"},
            },
        },
    })


@pytest.mark.parametrize("case", shop.CASES)
def test_refund(case, tmp_path):
    db = tmp_path / "shop.db"
    shop.make(db)
    pending = begin_write(contract(db), {"order": 1, "amount": 40}, actor=Actor("agent", "bot"), ledger=None)
    shop.act(db, shop.CASES[case][0])
    result = verify_write(pending)
    assert result.verified, (result.outcome, result.reasons)
