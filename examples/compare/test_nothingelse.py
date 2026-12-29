import pytest
import shop
from nothingelse import expect_only, inserted, updated


@pytest.mark.parametrize("case", shop.CASES)
def test_refund(case, tmp_path):
    db = tmp_path / "shop.db"
    shop.make(db)
    # --- what a user writes
    with expect_only(
        db,
        updated("orders", {"id": 1}, status="refunded"),
        inserted("refunds", order_id=1, amount=40),
    ):
        shop.act(db, shop.CASES[case][0])
