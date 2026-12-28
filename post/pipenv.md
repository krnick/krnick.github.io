---
title: "Pipenv usage"
date: 2020-09-24 06:15:06
updated: 2025-06-30 10:40:10
categories: [Python]
tags: [pipenv, packaging]
---

# Install from github

```bash
pipenv install -e git+https://github.com/quark-engine/quark-engine.git#egg=quark-engine
```

- First “quark-enigne”: user
- Second “quark-engine”: repo
- @develop: The branch what you want to install
- #egg=quark-engine: The package name that will be recorded in pipenv
