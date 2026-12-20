---
id: coding/git-and-commits
name: git-and-commits
category: coding
description: Conventional commit titles, clean diffs, branch hygiene, and PR summaries.
tags: [git, commit, pr, diff]
---

# Git & Commit Craft

1. Inspect staged/unstaged diffs carefully before drafting a commit title.
2. Use concise conventional format: `type(scope): imperative summary` (<= 72 chars).
3. Never commit secrets, `.env`, or large build caches.
4. Group logically related changes; explain *why* in the PR body.
