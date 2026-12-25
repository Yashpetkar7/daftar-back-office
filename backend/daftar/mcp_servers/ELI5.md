# mcp_servers/ in plain words

These are pretend versions of the systems a distributor already has: the accounting system (ERP), the warehouse
(WMS), the customer list (CRM), an outbox for emails, and an e-invoicing provider.

The agents talk to them through "tools", like buttons: "get invoice", "create credit note". Reading buttons are free
to press. Writing buttons (create a credit note, book a return) only work if you bring a ticket that says a person
approved this exact action, and that person is not the one who asked for it.

They are served over MCP, a standard way for AI agents to call tools. That is the point for a real customer:
unplug the pretend ERP, plug in theirs, and the rest of Daftar does not change.
