Use "patch_format": "block_replacement". Each entry of "changes" has:
- "path": one of EDITABLE_FILES;
- "old_block": text copied EXACTLY from the provided file content (same characters,
  whitespace and indentation). It must occur exactly once in that file: include enough
  surrounding lines to make it unique. Line numbers are not part of the file content;
- "new_block": the replacement text for exactly that block.
Several changes to the same file are allowed if their old blocks do not overlap.
"target_files" lists every changed path once.
