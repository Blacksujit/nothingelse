One right and five wrong refunds, checked four ways. The wrong ones are meant to fail:

    pip install nothingelse pytest openadapt-flow==4.3.0
    python -m pytest examples/compare

Expected: 19 failed, 5 passed. `test_oa_diff.py` passes the wrong amount; every other file passes only the correct refund.
