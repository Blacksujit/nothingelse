# Security

Please report security problems privately: on GitHub, open the **Security** tab and choose **Report a vulnerability**.
Do not open a public issue for them.

`nothingelse` reads every row of the database you point it at, and prints changed rows when a test fails. Use a test database,
not one with real customer data: the rows would end up in your test logs.

Only the latest version gets fixes.
