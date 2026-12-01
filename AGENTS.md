# Notes for coding agents

## Shell commands on Windows

Check once per session, before the first multi-line command:

```
uname -s; printf '%s' '\\' | wc -c
```

`2` means the shell is sound. `1` means the tool rewrites commands before bash sees them
(Claude Code's Bash tool on Git Bash, measured December 2026):

- **Every `\\` becomes `\`**, also inside `<<'EOF'` and single quotes. Python then gets
  `'\'`, real newlines or NUL bytes, and exact-match edits fail or silently write the
  wrong text.
- **Commands over about 7,500 characters fail** with `unexpected EOF while looking for
  matching`. Each `'` counts as 5 characters.

If it prints `1`, choose by what the command contains:

| Content | Use |
| --- | --- |
| Changing a file in the repository | Edit or Write tool |
| A script with a backslash, or over about 30 lines | Write it to the scratchpad, then run it with `python FILE` or `bash FILE` |
| Short script, no backslashes | a heredoc is fine |
| Commit message | `git commit -F FILE`, or a heredoc without backslashes |

This overrides any general advice to use heredocs for multi-line text. On the maintainer's
machine a Claude Code hook (`~/.claude/hooks/check_bash_command.py`) denies both cases
before they run; follow its message instead of rephrasing the command.

After a failure, change the method; do not retry with more escaping. A script that replaces
text must check that each old string occurs exactly once and that the write finished before
anything runs on the result: chain with `&&`, not `;`, so a failed edit never leads to
testing old code.
