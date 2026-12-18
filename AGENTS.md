# GEO Eval

Work only on the current approved task. Read the applicable requirements, contract,
tests and authorization first. Check Git root, branch, HEAD, status, staged and
unstaged changes. Preserve unrelated work and record untracked candidates.

Use the existing approved Python environment. Target CPython >=3.14.11,<3.15 on Windows AMD64. Only 3.14.11 has been tested in this range.
Run from the repository root in PowerShell without installing this project.

```powershell
.\.venv\Scripts\python.exe -IB -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); unittest.main(module=None,argv=['unittest','discover','-s','tests','-v'])"
```

Fix independent expectations before implementation. Test positive and negative
cases. Keep failures and untested items visible. Review the candidate files,
English and Chinese documentation, contract compatibility and actual outputs.
Keep the pinned schema byte-identical. Structural validity cannot establish
research validity, provenance or factual accuracy.

Use only original synthetic fixtures here. Keep credentials, private material,
local evidence and research records outside the repository. Record commands,
exit codes, candidate hashes, risks and handoff in the private project records.
Do not change frozen decisions or licenses without approval. Network, installs,
commits, remote actions, builds and releases require explicit authorization.
