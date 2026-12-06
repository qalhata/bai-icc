"""Run with the same Python interpreter used by the student notebook kernel."""
import importlib
import importlib.metadata
import json
import sys
import urllib.request

failed = False
print('Python:', sys.executable)
print('Version:', sys.version.split()[0])
for package in ['requests', 'chromadb', 'rich', 'ollama', 'ipykernel']:
    try:
        importlib.import_module(package)
        print('PASS', package, importlib.metadata.version(package))
    except Exception as exc:
        failed = True
        print('FAIL', package, str(exc))
try:
    with urllib.request.urlopen('http://localhost:11434/api/tags', timeout=10) as response:
        names = {m['name'] for m in json.load(response)['models']}
    for model in ['mistral', 'nomic-embed-text', 'llama3.2:3b']:
        present = model in names or (':' not in model and model + ':latest' in names)
        print('PASS' if present else 'FAIL', 'Ollama model', model)
        failed |= not present
except Exception as exc:
    failed = True
    print('FAIL Ollama connection:', str(exc))
print('Preflight FAILED' if failed else 'Preflight PASSED: now run the notebooks end to end.')
sys.exit(1 if failed else 0)
