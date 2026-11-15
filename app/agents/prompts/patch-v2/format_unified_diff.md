Use "patch_format": "unified_diff". Each entry of "changes" has:
- "path": one of EDITABLE_FILES;
- "diff": a unified diff for exactly that one file, with headers "--- a/<path>" and
  "+++ b/<path>" and hunks "@@ -<old_start>,<old_count> +<new_start>,<new_count> @@".
The file contents are shown with line numbers ("   12| code"); the numbers and the "| "
separator are NOT part of the file. Hunk positions are applied exactly as written: no fuzzy
matching and no offset search. Every context line (prefix " ") and removed line (prefix "-")
must match the file exactly at the stated line numbers, including indentation; blank context
lines still need the leading space. Hunk line counts must be correct.
"target_files" lists every changed path once.
