"""Versioned retry notices for the ``retry_no_feedback`` strategy (see ``app.agents.retry_notice``).

Kept outside ``app.agents.prompts`` on purpose: adding a file to a prompt version directory
would change that version's content hash (``patch-v2``) and break comparability with
experiments that already used it.
"""
