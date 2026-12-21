#!/usr/bin/env python3
"""Bounded SystemVerilog RTL/DV source navigation, indexing, and optional
compiler-backed analysis through Verible LSP, fast workspace indexing, and
lazy scoped pyslang elaboration.

Parsing/indexing is not simulation, synthesis, CDC/RDC, or VCS sign-off.
"""
import argparse
from collections import OrderedDict, defaultdict, deque
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shlex
import subprocess
import sys
import tempfile
import threading
from urllib.parse import unquote, urlparse

from mcp.server.fastmcp import FastMCP

MAX_RESPONSE = 12000
MAX_FRAME = 16 * 1024 * 1024
MAX_SOURCE = 8 * 1024 * 1024
MAX_INDEX_FILE_BYTES = 2 * 1024 * 1024
MAX_SYMBOL_CACHE_BYTES = 4 * 1024 * 1024
MAX_SYMBOL_CACHE_DOCUMENTS = 32
MAX_PYSLANG_SCOPES = 4
MAX_WORKSPACE_INDEX_FILES = 20000
SV_SUFFIXES = ('.sv', '.svh', '.svp', '.v', '.vh', '.vp')
ENCRYPTED_SUFFIXES = ('.svp', '.vp')
EXTRA_HDL_SUFFIXES = ('.svi', '.vih')
CACHE_SCHEMA_VERSION = 1

_DECL_PATTERNS = (
    ('module', re.compile(r'^\s*module\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
    ('interface', re.compile(r'^\s*interface\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
    ('package', re.compile(r'^\s*package\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
    ('program', re.compile(r'^\s*program\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
    ('class', re.compile(
        r'^\s*(?:virtual\s+)?class\s+(?:automatic\s+|static\s+)?([A-Za-z_][A-Za-z0-9_$]*)'
        r'(?:\s*#\s*\([^;]*?\))?(?:\s+extends\s+([A-Za-z_][A-Za-z0-9_$:]*))?\b'
    )),
    ('typedef', re.compile(r'^\s*typedef\b[^;]*?\b([A-Za-z_][A-Za-z0-9_$]*)\s*;')),
    ('task', re.compile(r'^\s*(?:virtual\s+|protected\s+|local\s+|static\s+|automatic\s+)*task\s+(?:automatic\s+|static\s+)?(?:[A-Za-z_][A-Za-z0-9_$]*::)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
    ('function', re.compile(r'^\s*(?:virtual\s+|protected\s+|local\s+|static\s+|automatic\s+|pure\s+)*function\s+(?:automatic\s+|static\s+)?(?:[A-Za-z_][A-Za-z0-9_$:#\[\],\s]+\s+)?(?:[A-Za-z_][A-Za-z0-9_$]*::)?([A-Za-z_][A-Za-z0-9_$]*)\b')),
)

_UVM_PATTERNS = {
    'class_hierarchy': re.compile(
        r'^\s*(?:virtual\s+)?class\s+([A-Za-z_][A-Za-z0-9_$]*)'
        r'(?:\s*#\s*\([^;]*?\))?\s+extends\s+([A-Za-z_][A-Za-z0-9_$:]*)'
    ),
    'config_db': re.compile(
        r'uvm_config_db\s*#\s*\(([^)]*)\)\s*::\s*(set|get)\s*\(([^;]{0,240})'
    ),
    'factory_override': re.compile(
        r'(`uvm_(?:component|object)(?:_param)?_utils(?:_begin)?\s*\(\s*([A-Za-z_][A-Za-z0-9_$]*)'
        r'|set_(?:type|inst)_override(?:_by_(?:type|name))?\s*\(([^;]{0,200}))'
    ),
    'virtual_interface': re.compile(
        r'\bvirtual\s+(?:interface\s+)?([A-Za-z_][A-Za-z0-9_$]*)\s+([A-Za-z_][A-Za-z0-9_$]*)\s*[;,)]'
    ),
    'ral_path': re.compile(
        r'(?:\b(get_reg_by_name|add_reg|get_field_by_name)\s*\(\s*"([^"]+)"'
        r'|\bclass\s+([A-Za-z_][A-Za-z0-9_$]*)\s+extends\s+uvm_reg(?:_block|_file)?\b)'
    ),
}

_PRAGMA_PROTECT_RE = re.compile(r'`pragma\s+protect\b')
_BLOCK_COMMENT_RE = re.compile(r'/\*.*?\*/', re.DOTALL)


def serialized(function):
    @wraps(function)
    def call(self, *args, **kwargs):
        with self.operation_lock:
            return function(self, *args, **kwargs)
    return call


class _PreparedSymbols:
    """Internal flat outline and its unchanged pagination identity."""
    def __init__(self, items):
        self.items = items
        encoded = json.dumps(items, sort_keys=True).encode()
        self.snapshot = hashlib.sha256(encoded).hexdigest()
        self.size = len(encoded)


def page(key, items, offset=0, limit=40, expected_snapshot=None, **metadata):
    """Paginate without silently discarding nested symbols or oversized rows."""
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError('offset >= 0 and limit in 1..100 required')
    if isinstance(items, _PreparedSymbols):
        identity, items = items.snapshot, items.items
    else:
        identity = hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()
    if expected_snapshot and identity != expected_snapshot:
        raise ValueError('Results changed; restart at offset 0')
    if offset > len(items):
        raise ValueError('Offset exceeds result count')
    result = {key: [], 'total': len(items), 'offset': offset, 'snapshot': identity,
              'next_offset': None, 'truncated': False, **metadata}
    encoded_rows = [json.dumps(item, ensure_ascii=True, separators=(',', ':')).encode()
                    for item in items[offset:offset + limit]]

    def fixed_size(truncated, next_offset):
        template = {key: [], 'total': len(items), 'offset': offset, 'snapshot': identity,
                    'next_offset': next_offset, 'truncated': truncated, **metadata}
        return len(json.dumps(template, ensure_ascii=True, separators=(',', ':')).encode()) - 2

    selected = []
    encoded_rows_size = 0
    for index, (item, encoded) in enumerate(zip(items[offset:offset + limit], encoded_rows), 1):
        candidate_offset = offset + index
        terminal = candidate_offset >= len(items)
        candidate_size = fixed_size(not terminal, None if terminal else candidate_offset)
        candidate_size += 2 + encoded_rows_size + len(encoded) + (1 if selected else 0)
        if candidate_size > MAX_RESPONSE - 256:
            if not selected:
                raise ValueError('One result exceeds output budget; narrow the query or inspect its source')
            break
        selected.append(item)
        encoded_rows_size += len(encoded) + (1 if selected[:-1] else 0)
    result[key].extend(selected)
    next_offset = offset + len(selected)
    result['truncated'] = next_offset < len(items)
    result['next_offset'] = next_offset if result['truncated'] else None
    return json.dumps(result, ensure_ascii=True, separators=(',', ':'))


def flatten_symbols(symbols):
    stack = [(item, '') for item in reversed(symbols)]
    flat = []
    while stack:
        item, parent = stack.pop()
        name = item.get('name', '')
        flat.append({k: item[k] for k in ('name', 'kind', 'range', 'selectionRange', 'location') if k in item} | {'parent': parent})
        stack.extend((child, parent + '.' + name if parent else name)
                     for child in reversed(item.get('children', [])))
    return flat


def _strip_inline_comment(line):
    """Strip // or # comments outside single/double-quoted strings."""
    quote = None
    escaped = False
    for index, ch in enumerate(line):
        if quote is not None:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
        elif ch == '#':
            return line[:index]
        elif ch == '/' and index + 1 < len(line) and line[index + 1] == '/':
            return line[:index]
    return line


def _parse_define_entry(raw_define):
    if '=' in raw_define:
        key, val = raw_define.split('=', 1)
        return key.strip(), val.strip()
    return raw_define.strip(), None


def parse_compile_args(args_text, *, base_dir, root, runfiles=None):
    """Extract structured include dirs, defines, library paths, top modules,
    and unsupported tokens from simulator compile args without rejecting
    explicitly mapped Bazel external paths."""
    include_dirs = []
    defines = {}
    lib_dirs = []
    lib_files = []
    lib_exts = []
    top_modules = []
    unsupported_flags = []
    nested_filelists = []
    seen_inc = set()

    def resolve_path(raw):
        p = Path(raw).expanduser()
        if runfiles is not None and not p.is_absolute():
            mapped = runfiles.get('__main__/' + raw) or runfiles.get(raw)
            if mapped:
                return Path(mapped).resolve(strict=False)
        if not p.is_absolute():
            p = base_dir / p
        return p.resolve(strict=False)

    def add_inc(raw):
        resolved = resolve_path(raw)
        key = str(resolved)
        if key not in seen_inc:
            seen_inc.add(key)
            include_dirs.append(key)

    def tokenize(text):
        for raw_line in text.splitlines():
            cleaned = _strip_inline_comment(raw_line).strip()
            if not cleaned:
                continue
            try:
                yield from shlex.split(cleaned, comments=False, posix=True)
            except ValueError:
                yield from cleaned.split()

    tokens = list(tokenize(args_text))
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith('+incdir+'):
            for entry in tok[len('+incdir+'):].split('+'):
                if entry:
                    add_inc(entry)
        elif tok == '-I' and i + 1 < len(tokens):
            i += 1
            add_inc(tokens[i])
        elif tok.startswith('-I') and len(tok) > 2:
            add_inc(tok[2:])
        elif tok.startswith('+define+'):
            for entry in tok[len('+define+'):].split('+'):
                if entry:
                    k, v = _parse_define_entry(entry)
                    if k:
                        defines[k] = v
        elif tok == '-D' and i + 1 < len(tokens):
            i += 1
            k, v = _parse_define_entry(tokens[i])
            if k:
                defines[k] = v
        elif tok.startswith('-D') and len(tok) > 2:
            k, v = _parse_define_entry(tok[2:])
            if k:
                defines[k] = v
        elif tok == '-y' and i + 1 < len(tokens):
            i += 1
            lib_dirs.append(str(resolve_path(tokens[i])))
        elif tok == '-v' and i + 1 < len(tokens):
            i += 1
            lib_files.append(str(resolve_path(tokens[i])))
        elif tok.startswith('+libext+'):
            for ext in tok[len('+libext+'):].split('+'):
                if ext and ext not in lib_exts:
                    lib_exts.append(ext)
        elif tok in ('-top', '--top-module', '-top-module') and i + 1 < len(tokens):
            i += 1
            if tokens[i] not in top_modules:
                top_modules.append(tokens[i])
        elif tok in ('-f', '-F') and i + 1 < len(tokens):
            i += 1
            nested_filelists.append(str(resolve_path(tokens[i])))
        elif tok.startswith(('-', '+')):
            unsupported_flags.append(tok)
        i += 1

    return {
        'include_dirs': include_dirs,
        'defines': defines,
        'lib_dirs': lib_dirs,
        'lib_files': lib_files,
        'lib_exts': lib_exts,
        'top_modules': top_modules,
        'nested_filelists': nested_filelists,
        'unsupported_flags': unsupported_flags,
    }


def _looks_encrypted(path, head_bytes):
    if path.suffix.lower() in ENCRYPTED_SUFFIXES:
        return True
    if b'\x00' in head_bytes:
        return True
    try:
        text = head_bytes.decode('utf-8', errors='ignore')
    except Exception:
        return True
    return bool(_PRAGMA_PROTECT_RE.search(text))


def _scope_match(path, root, scope_prefix):
    if not scope_prefix:
        return True
    norm = scope_prefix.replace('\\', '/').strip('/')
    try:
        rel = path.resolve().relative_to(root).as_posix()
        return rel == norm or rel.startswith(norm + '/') or norm in rel
    except ValueError:
        return norm in path.as_posix()


def _display_path(path, root):
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return str(path.resolve())


class WorkspaceSymbolIndex:
    """Fast per-file incremental SV/UVM declaration index (Tier 1).

    Invalidates strictly per file by (mtime_ns, size), avoids full-SoC
    rebuilds, skips encrypted/binary/>2MiB sources, and optionally stores its
    cache outside the checkout in the OS temp directory.
    """

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.lock = threading.Lock()
        self._entries = {}  # str(path) -> {'mtime_ns': int, 'size': int, 'symbols': list, 'encrypted': bool}
        root_hash = hashlib.sha256(str(self.root).encode('utf-8')).hexdigest()[:16]
        self.cache_dir = Path(tempfile.gettempdir()) / f'soc-lsp-cache-{root_hash}'
        self.cache_file = self.cache_dir / 'workspace_symbols_v1.json'
        self._load_disk_cache()

    def _load_disk_cache(self):
        try:
            if not self.cache_file.is_file():
                return
            data = json.loads(self.cache_file.read_text(encoding='utf-8'))
            if data.get('schema_version') == CACHE_SCHEMA_VERSION and data.get('root') == str(self.root):
                entries = data.get('entries')
                if isinstance(entries, dict):
                    self._entries = entries
        except Exception:
            self._entries = {}

    def _save_disk_cache(self):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_file.with_suffix('.tmp')
            payload = {
                'schema_version': CACHE_SCHEMA_VERSION,
                'root': str(self.root),
                'entries': self._entries,
            }
            tmp.write_text(json.dumps(payload, separators=(',', ':')), encoding='utf-8')
            tmp.replace(self.cache_file)
        except Exception:
            pass

    @staticmethod
    def _scan_file(path, root):
        stat = path.stat()
        if stat.st_size > MAX_INDEX_FILE_BYTES:
            return {'mtime_ns': stat.st_mtime_ns, 'size': stat.st_size, 'symbols': [], 'encrypted': False, 'skipped': 'too_large'}
        with path.open('rb') as stream:
            raw = stream.read(MAX_INDEX_FILE_BYTES + 1)
        if _looks_encrypted(path, raw[:4096]):
            return {'mtime_ns': stat.st_mtime_ns, 'size': stat.st_size, 'symbols': [], 'encrypted': True}
        text = raw.decode('utf-8', errors='replace')
        rel = _display_path(path, root)
        symbols = []
        current_scope = ''
        scope_stack = []
        in_block_comment = False
        for line_no, raw_line in enumerate(text.splitlines()):
            line = raw_line
            if in_block_comment:
                end_idx = line.find('*/')
                if end_idx == -1:
                    continue
                line = line[end_idx + 2:]
                in_block_comment = False
            while '/*' in line:
                start_idx = line.find('/*')
                end_idx = line.find('*/', start_idx + 2)
                if end_idx == -1:
                    line = line[:start_idx]
                    in_block_comment = True
                    break
                line = line[:start_idx] + line[end_idx + 2:]
            slash_idx = line.find('//')
            if slash_idx != -1:
                line = line[:slash_idx]
            stripped = line.strip()
            if not stripped:
                continue
            if re.match(r'^end(?:module|interface|package|program|class)\b', stripped):
                if scope_stack:
                    scope_stack.pop()
                    current_scope = scope_stack[-1] if scope_stack else ''
                continue
            for kind, pattern in _DECL_PATTERNS:
                match = pattern.match(line)
                if not match:
                    continue
                name = match.group(1)
                if not name:
                    continue
                col = match.start(1)
                entry = {
                    'name': name,
                    'kind': kind,
                    'file': rel,
                    'line': line_no,
                    'column': col,
                    'parent': current_scope,
                }
                if kind == 'class' and match.lastindex and match.lastindex >= 2 and match.group(2):
                    entry['extends'] = match.group(2)
                symbols.append(entry)
                if kind in ('module', 'interface', 'package', 'program', 'class'):
                    scope_stack.append(name)
                    current_scope = name
                break
        return {'mtime_ns': stat.st_mtime_ns, 'size': stat.st_size, 'symbols': symbols, 'encrypted': False}

    def refresh_files(self, paths):
        updated = 0
        with self.lock:
            for path in paths[:MAX_WORKSPACE_INDEX_FILES]:
                try:
                    stat = path.stat()
                except OSError:
                    continue
                key = str(path.resolve())
                existing = self._entries.get(key)
                if existing and existing.get('mtime_ns') == stat.st_mtime_ns and existing.get('size') == stat.st_size:
                    continue
                try:
                    self._entries[key] = self._scan_file(path, self.root)
                    updated += 1
                except OSError:
                    continue
            if updated:
                self._save_disk_cache()
        return updated

    def query(self, paths, query='', kind='', scope_prefix=''):
        scoped = [p for p in paths if _scope_match(p, self.root, scope_prefix)]
        self.refresh_files(scoped)
        needle = query.casefold().strip()
        kind_filter = kind.casefold().strip()
        hits = []
        with self.lock:
            for path in scoped:
                entry = self._entries.get(str(path.resolve()))
                if not entry:
                    continue
                for sym in entry.get('symbols', ()):
                    if kind_filter and sym.get('kind', '').casefold() != kind_filter:
                        continue
                    if needle and needle not in sym.get('name', '').casefold() and needle not in sym.get('extends', '').casefold():
                        continue
                    hits.append(sym)
        hits.sort(key=lambda s: (s['file'], s['line'], s['column'], s['name']))
        return hits

    def stats(self):
        with self.lock:
            total_symbols = sum(len(e.get('symbols', ())) for e in self._entries.values())
            encrypted = sum(1 for e in self._entries.values() if e.get('encrypted'))
            return {
                'indexed_files': len(self._entries),
                'symbols': total_symbols,
                'encrypted_skipped': encrypted,
                'cache_file': str(self.cache_file),
            }


def scan_uvm_patterns(paths, root, pattern_type, query='', scope_prefix=''):
    """Fast DV/UVM structural search across scoped sources (zero elaboration)."""
    pattern = _UVM_PATTERNS.get(pattern_type)
    if pattern is None:
        raise ValueError('Unsupported pattern_type; expected one of: ' + ', '.join(sorted(_UVM_PATTERNS)))
    needle = query.casefold().strip()
    hits = []
    for path in paths:
        if not _scope_match(path, root, scope_prefix):
            continue
        try:
            stat = path.stat()
            if stat.st_size > MAX_INDEX_FILE_BYTES:
                continue
            with path.open('rb') as stream:
                raw = stream.read(MAX_INDEX_FILE_BYTES + 1)
            if _looks_encrypted(path, raw[:4096]):
                continue
            text = raw.decode('utf-8', errors='replace')
        except OSError:
            continue
        rel = _display_path(path, root)
        for line_no, raw_line in enumerate(text.splitlines()):
            line = _BLOCK_COMMENT_RE.sub(' ', raw_line)
            slash = line.find('//')
            if slash != -1:
                line = line[:slash]
            match = pattern.search(line)
            if not match:
                continue
            snippet = line.strip()[:220]
            if needle and needle not in snippet.casefold():
                continue
            hit = {
                'pattern_type': pattern_type,
                'file': rel,
                'line': line_no,
                'column': match.start(),
                'snippet': snippet,
            }
            if pattern_type == 'class_hierarchy':
                hit['class'] = match.group(1)
                hit['extends'] = match.group(2)
            elif pattern_type == 'config_db':
                hit['type'] = match.group(1).strip()
                hit['op'] = match.group(2)
            elif pattern_type == 'virtual_interface':
                hit['interface_type'] = match.group(1)
                hit['instance_name'] = match.group(2)
            elif pattern_type == 'ral_path':
                hit['op'] = match.group(1) or 'uvm_reg_subclass'
                hit['symbol'] = match.group(2) or match.group(3)
            hits.append(hit)
    hits.sort(key=lambda h: (h['file'], h['line'], h['column']))
    return hits


def _probe_pyslang():
    try:
        import pyslang  # type: ignore
        return pyslang, getattr(pyslang, '__version__', 'installed')
    except ImportError:
        return None, None


class PyslangAnalyzer:
    """Optional, scoped, lazy pyslang compiler backend (Tier 3).

    Improvements over standalone pyslang-mcp for large SoC/DV checkouts:
    - Reuses soc-lsp's _allowed_source policy (accepts mapped Bazel externals).
    - Compiles only the requested scope/files + manifest include_dirs/defines.
    - Explicitly skips encrypted .svp/.vp sources instead of crashing.
    - Caches up to MAX_PYSLANG_SCOPES independent scopes by (config, mtimes).
    - Performs lazy AST/symbol inspection instead of eager full-SoC indexing.
    """

    def __init__(self, root, allowed_source_fn):
        self.root = Path(root).resolve()
        self._allowed_source = allowed_source_fn
        self._cache = OrderedDict()  # cache_key -> (mtimes_tuple, bundle)
        self._lock = threading.Lock()

    def status(self):
        mod, version = _probe_pyslang()
        return {
            'available': mod is not None,
            'version': version,
            'cached_scopes': len(self._cache),
            'max_cached_scopes': MAX_PYSLANG_SCOPES,
            'install_hint': None if mod is not None else 'pip install pyslang (optional; enables Tier-3 compiler-backed RTL tools)',
        }

    def _unavailable(self):
        return {
            'available': False,
            'reason': 'pyslang is not installed in the MCP Python environment',
            'hint': 'Install pyslang to enable rtl_hierarchy, instance_connections, trace_connectivity, and diagnostics_summary. Tier-1/Tier-2 tools remain active.',
        }

    def _compile_scope(self, files, include_dirs, defines, top_modules):
        pyslang, _ = _probe_pyslang()
        if pyslang is None:
            return None, self._unavailable()

        clean_files = []
        skipped_encrypted = []
        for f in files:
            p = Path(f).resolve()
            if not self._allowed_source(p):
                raise ValueError(f'Source is outside allowed scope: {p}')
            if not p.is_file():
                raise ValueError(f'Source file does not exist: {p}')
            try:
                with p.open('rb') as stream:
                    head = stream.read(4096)
            except OSError as exc:
                raise ValueError(f'Cannot read source: {p}: {exc}') from exc
            if _looks_encrypted(p, head):
                skipped_encrypted.append(_display_path(p, self.root))
                continue
            clean_files.append(p)

        if not clean_files:
            return None, {
                'available': True,
                'error': 'No unencrypted source files in requested scope',
                'skipped_encrypted': skipped_encrypted,
            }

        cfg_payload = json.dumps({
            'files': [str(p) for p in clean_files],
            'include_dirs': sorted(str(d) for d in include_dirs),
            'defines': sorted((k, v) for k, v in defines.items()),
            'top_modules': sorted(top_modules),
        }, sort_keys=True)
        cache_key = hashlib.sha256(cfg_payload.encode('utf-8')).hexdigest()
        mtimes = tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in clean_files)

        with self._lock:
            cached = self._cache.get(cache_key)
            if cached and cached[0] == mtimes:
                self._cache.move_to_end(cache_key)
                return cached[1], None

        source_manager = pyslang.SourceManager()
        for inc in include_dirs:
            if Path(inc).is_dir():
                source_manager.addUserDirectories(str(inc))

        bag = pyslang.Bag()
        if include_dirs or defines:
            pp = pyslang.PreprocessorOptions()
            inc_list = [str(d) for d in include_dirs if Path(d).is_dir()]
            if inc_list:
                pp.additionalIncludePaths = inc_list
            predefines = [k if v is None else f'{k}={v}' for k, v in sorted(defines.items())]
            if predefines:
                pp.predefines = predefines
            bag.preprocessorOptions = pp
        if top_modules:
            comp_opts = pyslang.CompilationOptions()
            comp_opts.topModules = set(top_modules)
            bag.compilationOptions = comp_opts

        compilation = pyslang.Compilation(bag)
        for p in clean_files:
            compilation.addSyntaxTree(pyslang.SyntaxTree.fromFile(str(p), source_manager, bag))

        bundle = {
            'compilation': compilation,
            'source_manager': source_manager,
            'diagnostic_engine': pyslang.DiagnosticEngine(source_manager),
            'skipped_encrypted': skipped_encrypted,
            'compiled_files': len(clean_files),
        }
        with self._lock:
            self._cache[cache_key] = (mtimes, bundle)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > MAX_PYSLANG_SCOPES:
                self._cache.popitem(last=False)
        return bundle, None

    def _loc(self, bundle, loc):
        if loc is None:
            return None
        sm = bundle['source_manager']
        try:
            if not getattr(loc, 'buffer', None):
                return None
            file_name = sm.getFileName(loc)
            line = sm.getLineNumber(loc)
            col = sm.getColumnNumber(loc)
            path_str = _display_path(Path(file_name), self.root) if file_name else None
            return {'file': path_str, 'line': int(line) - 1, 'column': int(col) - 1}
        except Exception:
            return None

    def get_hierarchy(self, files, include_dirs, defines, top_modules, max_depth=3):
        bundle, err = self._compile_scope(files, include_dirs, defines, top_modules)
        if err:
            return None, err
        root = bundle['compilation'].getRoot()
        items = []

        def walk(inst, depth):
            items.append({
                'path': str(inst.hierarchicalPath),
                'name': str(inst.name),
                'definition': str(getattr(inst.definition, 'name', '')),
                'depth': depth,
                'location': self._loc(bundle, getattr(inst, 'location', None)),
            })
            if depth >= max_depth:
                return
            for member in inst.body:
                kind = getattr(member, 'kind', None)
                if kind is not None and kind.name == 'Instance':
                    walk(member, depth + 1)

        for top in root.topInstances:
            walk(top, 0)
        return items, {
            'available': True,
            'compiled_files': bundle['compiled_files'],
            'skipped_encrypted': bundle['skipped_encrypted'],
            'max_depth': max_depth,
        }

    def get_instance_connections(self, instance_path, files, include_dirs, defines, top_modules):
        bundle, err = self._compile_scope(files, include_dirs, defines, top_modules)
        if err:
            return None, err
        target = bundle['compilation'].getRoot().lookupName(instance_path)
        if target is None or getattr(getattr(target, 'kind', None), 'name', '') != 'Instance':
            return [], {
                'available': True,
                'found': False,
                'instance_path': instance_path,
                'compiled_files': bundle['compiled_files'],
                'skipped_encrypted': bundle['skipped_encrypted'],
            }
        rows = []
        for conn in getattr(target, 'portConnections', ()):
            port = getattr(conn, 'port', None)
            expr = conn.getExpression() if hasattr(conn, 'getExpression') else None
            direction = getattr(getattr(port, 'direction', None), 'name', None)
            rows.append({
                'port': str(getattr(port, 'name', '')),
                'direction': direction,
                'expression': str(getattr(expr, 'syntax', '') or '').strip()[:160],
                'location': self._loc(bundle, getattr(port, 'location', None)),
            })
        return rows, {
            'available': True,
            'found': True,
            'instance_path': str(target.hierarchicalPath),
            'definition': str(getattr(target.definition, 'name', '')),
            'compiled_files': bundle['compiled_files'],
            'skipped_encrypted': bundle['skipped_encrypted'],
        }

    def trace_connectivity(self, signal_name, direction, max_hops, files, include_dirs, defines, top_modules):
        bundle, err = self._compile_scope(files, include_dirs, defines, top_modules)
        if err:
            return None, err
        if direction not in ('driver', 'load', 'both'):
            raise ValueError('direction must be driver, load, or both')
        if not 1 <= max_hops <= 8:
            raise ValueError('max_hops must be in 1..8')

        edges_out = defaultdict(list)
        edges_in = defaultdict(list)
        target_lower = signal_name.casefold()
        matched_nodes = set()

        def expr_symbols(node):
            found = []
            if node is None:
                return found
            def v(child):
                kind = getattr(child, 'kind', None)
                if kind is not None and kind.name == 'NamedValue':
                    sym = getattr(child, 'symbol', None)
                    if sym is not None:
                        found.append(str(getattr(sym, 'hierarchicalPath', getattr(sym, 'name', ''))))
                return True
            if hasattr(node, 'visit'):
                node.visit(v)
            return found

        def visit(sym):
            kind = getattr(sym, 'kind', None)
            kind_name = kind.name if kind is not None else ''
            if kind_name == 'Instance':
                inst_path = str(sym.hierarchicalPath)
                for conn in getattr(sym, 'portConnections', ()):
                    port = getattr(conn, 'port', None)
                    formal = f'{inst_path}.{getattr(port, "name", "")}'
                    pdir = getattr(getattr(port, 'direction', None), 'name', '')
                    expr = conn.getExpression() if hasattr(conn, 'getExpression') else None
                    for actual in expr_symbols(expr):
                        src, dst = (formal, actual) if pdir == 'Out' else (actual, formal)
                        edge = {'source': src, 'target': dst, 'kind': 'port_binding', 'direction': pdir}
                        edges_out[src].append(edge)
                        edges_in[dst].append(edge)
                        if pdir == 'InOut':
                            rev = {'source': dst, 'target': src, 'kind': 'port_binding', 'direction': pdir}
                            edges_out[dst].append(rev)
                            edges_in[src].append(rev)
            elif type(sym).__name__ == 'AssignmentExpression':
                lhs_syms = expr_symbols(getattr(sym, 'left', None))
                rhs_syms = expr_symbols(getattr(sym, 'right', None))
                loc = self._loc(bundle, getattr(getattr(sym, 'syntax', None), 'location', None))
                for src in rhs_syms:
                    for dst in lhs_syms:
                        edge = {'source': src, 'target': dst, 'kind': 'assignment', 'location': loc}
                        edges_out[src].append(edge)
                        edges_in[dst].append(edge)
            elif getattr(sym, 'name', None) and target_lower in str(sym.name).casefold():
                matched_nodes.add(str(getattr(sym, 'hierarchicalPath', sym.name)))
            return True

        bundle['compilation'].getRoot().visit(visit)
        queue_items = deque((n, 0) for n in sorted(matched_nodes)[:50])
        visited_nodes = set(n for n, _ in queue_items)
        results = []
        seen_edges = set()
        while queue_items:
            node, hop = queue_items.popleft()
            if hop >= max_hops:
                continue
            candidates = []
            if direction in ('load', 'both'):
                candidates.extend((e, e['target']) for e in edges_out.get(node, ()))
            if direction in ('driver', 'both'):
                candidates.extend((e, e['source']) for e in edges_in.get(node, ()))
            for edge, nxt in candidates:
                ekey = (edge['source'], edge['target'], edge['kind'])
                if ekey not in seen_edges:
                    seen_edges.add(ekey)
                    results.append({**edge, 'hop': hop + 1})
                if nxt not in visited_nodes:
                    visited_nodes.add(nxt)
                    queue_items.append((nxt, hop + 1))

        return results, {
            'available': True,
            'seed_nodes': len(matched_nodes),
            'direction': direction,
            'max_hops': max_hops,
            'compiled_files': bundle['compiled_files'],
            'skipped_encrypted': bundle['skipped_encrypted'],
            'evidence': 'structural_frontend_only',
        }

    def summarize_diagnostics(self, files, include_dirs, defines, top_modules, max_codes=40):
        bundle, err = self._compile_scope(files, include_dirs, defines, top_modules)
        if err:
            return err
        engine = bundle['diagnostic_engine']
        diags = bundle['compilation'].getAllDiagnostics()
        counts = defaultdict(lambda: {'count': 0, 'severity': '', 'sample': ''})
        total = 0
        for d in diags:
            total += 1
            code = str(getattr(d, 'code', 'unknown'))
            info = counts[code]
            info['count'] += 1
            if not info['sample']:
                try:
                    info['sample'] = engine.reportAll(bundle['source_manager'], [d]).strip()[:240]
                except Exception:
                    info['sample'] = code
        grouped = [
            {'code': code, 'count': meta['count'], 'sample': meta['sample']}
            for code, meta in sorted(counts.items(), key=lambda kv: (-kv[1]['count'], kv[0]))
        ]
        return {
            'available': True,
            'total_diagnostics': total,
            'unique_codes': len(grouped),
            'groups': grouped[:max(1, min(max_codes, 100))],
            'truncated': len(grouped) > max(1, min(max_codes, 100)),
            'compiled_files': bundle['compiled_files'],
            'skipped_encrypted': bundle['skipped_encrypted'],
        }


class VeribleLSPBridge:
    def __init__(self, verible_path=None, root=None, timeout=20):
        self.root = Path(root).resolve() if root else self.find_workspace_root(str(Path.cwd()))
        config_path = self.root / '.claude/soc-lsp.json'
        config = json.loads(config_path.read_text()) if config_path.is_file() else {}
        self.verible_path = verible_path or config.get('verible_path', 'verible-verilog-ls')
        self.bazel_target = config.get('bazel_target')
        self.timeout = timeout
        self.process = None
        self.msg_id = 0
        self.lock = threading.Lock()
        self.operation_lock = threading.RLock()
        self.write_lock = threading.Lock()
        self._workspace_root = None
        self._initialized = False
        self._opened_documents = {}
        self._versions = {}
        self.diagnostics = {}
        self.capabilities = {}
        self.index = None
        self.index_sources = set()
        self.index_artifacts = {}
        self.compile_manifest = None
        self._ordered_sources = []
        self._index_temp = None
        self._responses = queue.Queue()
        self._symbol_cache = OrderedDict()
        self._symbol_cache_bytes = 0
        self.workspace_index = WorkspaceSymbolIndex(self.root)
        self.pyslang = PyslangAnalyzer(self.root, self._allowed_source)

    def find_workspace_root(self, file_path):
        p = Path(file_path).resolve()
        start = p if p.is_dir() else p.parent
        return next((r for r in (start, *start.parents) if (r / '.git').exists() or (r / '.mcp.json').exists()), start)

    def _source(self, file_path):
        p = Path(file_path).resolve()
        if self._workspace_root and not self._allowed_source(p):
            raise ValueError('Source is outside the fixed checkout root')
        if p.suffix.lower() not in SV_SUFFIXES or not p.is_file():
            raise ValueError('Expected an existing SystemVerilog/Verilog source file')
        return p

    def _allowed_source(self, path):
        return path.is_relative_to(self.root) or path in self.index_sources

    def _active_sources(self):
        if self._ordered_sources:
            return list(self._ordered_sources)
        return sorted(self.index_sources)

    def _resolve_scope_inputs(self, scope_prefix='', files_json='', top_module=''):
        manifest = self.compile_manifest or {}
        include_dirs = list(manifest.get('include_dirs', ()))
        defines = dict(manifest.get('defines', {}))
        top_modules = [top_module] if top_module else list(manifest.get('top_modules', ()))
        if files_json:
            parsed = json.loads(files_json)
            if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
                raise ValueError('files_json must be a JSON array of file paths')
            files = []
            for item in parsed:
                p = Path(item)
                if not p.is_absolute():
                    p = (self.root / p).resolve()
                else:
                    p = p.resolve()
                files.append(p)
        else:
            files = [p for p in self._active_sources() if _scope_match(p, self.root, scope_prefix)]
        return files, include_dirs, defines, top_modules

    @serialized
    def start(self, workspace_root=None):
        if workspace_root and Path(workspace_root).resolve() != self.root:
            raise ValueError('Cannot switch checkout in a live MCP server')
        if self.process and self.process.poll() is None and self._initialized:
            return
        self.stop()
        self._workspace_root = self.root
        argv = [self.verible_path]
        if self.index:
            argv += ['--file_list_path=' + self.index['effective_filelist']]
        else:
            if self._index_temp is None:
                self._index_temp = tempfile.TemporaryDirectory(prefix='soc-lsp-index-')
            empty = Path(self._index_temp.name) / 'verible.filelist'
            empty.write_text('', encoding='utf-8')
            argv += ['--file_list_path=' + str(empty)]
        self.process = subprocess.Popen(argv, cwd=self.root, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._responses = queue.Queue()
        threading.Thread(target=self._read_loop, args=(self.process, self._responses), daemon=True).start()
        try:
            result = self._send_message('initialize', {
                'processId': os.getpid(), 'rootPath': str(self.root), 'rootUri': self.root.as_uri(),
                'capabilities': {'textDocument': {'publishDiagnostics': {'versionSupport': True}}, 'workspace': {}}})
            self.capabilities = result.get('capabilities', {})
            self._send_notification('initialized', {})
            self._initialized = True
        except BaseException:
            self.stop()
            raise

    @staticmethod
    def _frame(stream):
        length = None
        for _ in range(32):
            line = stream.readline(4097)
            if not line or len(line) > 4096:
                raise RuntimeError('LSP closed or malformed header')
            if line in (b'\r\n', b'\n'):
                break
            if line.lower().startswith(b'content-length:'):
                length = int(line.split(b':', 1)[1])
        if length is None or not 0 <= length <= MAX_FRAME:
            raise RuntimeError('Invalid LSP frame length')
        payload = bytearray()
        while len(payload) < length:
            part = stream.read(length - len(payload))
            if not part:
                raise RuntimeError('Truncated LSP frame')
            payload.extend(part)
        return json.loads(payload.decode('utf-8'))

    def _read_loop(self, process, responses):
        try:
            while True:
                responses.put(self._frame(process.stdout))
        except Exception as exc:
            responses.put(exc)

    def _write(self, message):
        payload = json.dumps(message, ensure_ascii=False).encode('utf-8')
        with self.write_lock:
            if not self.process or self.process.poll() is not None:
                raise RuntimeError('LSP server is not running')
            self.process.stdin.write(b'Content-Length: ' + str(len(payload)).encode() + b'\r\n\r\n' + payload)
            self.process.stdin.flush()

    def _send_notification(self, method, params):
        self._write({'jsonrpc': '2.0', 'method': method, 'params': params})

    def _send_message(self, method, params):
        import time
        with self.lock:
            self.msg_id += 1
            mid = self.msg_id
            self._write({'jsonrpc': '2.0', 'id': mid, 'method': method, 'params': params})
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    item = self._responses.get(timeout=max(0.001, deadline - time.monotonic()))
                except queue.Empty:
                    self.stop()
                    raise TimeoutError('Verible request timed out: ' + method)
                if isinstance(item, Exception):
                    self.stop()
                    raise item
                if item.get('method') == 'textDocument/publishDiagnostics':
                    p = item['params']
                    self.diagnostics[p['uri']] = p
                elif 'method' in item and 'id' in item:
                    self._write({'jsonrpc': '2.0', 'id': item['id'], 'error': {'code': -32601, 'message': 'Client method unsupported'}})
                elif item.get('id') == mid:
                    if 'error' in item:
                        raise RuntimeError('Verible LSP error: ' + str(item['error'])[:1000])
                    return item.get('result')
                if time.monotonic() >= deadline:
                    self.stop()
                    raise TimeoutError('Verible request timed out: ' + method)

    @serialized
    def stop(self):
        process = self.process
        if process:
            try:
                process.terminate()
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=5)
            finally:
                for stream in (process.stdin, process.stdout):
                    if stream:
                        stream.close()
        self.process = None
        self._initialized = False
        self._opened_documents.clear()
        self._versions.clear()
        self.diagnostics.clear()
        self._symbol_cache.clear()
        self._symbol_cache_bytes = 0

    def _file_to_uri(self, file_path):
        return Path(file_path).resolve().as_uri()

    def _uri_to_file(self, uri):
        parsed = urlparse(uri)
        if parsed.scheme != 'file' or parsed.netloc not in ('', 'localhost'):
            raise ValueError('Unsupported source URI')
        path = unquote(parsed.path)
        if os.name == 'nt' and len(path) > 2 and path[0] == '/' and path[2] == ':':
            path = path[1:]
        return path

    def _ensure_document_open(self, file_path):
        path = self._source(file_path)
        with path.open('rb') as stream:
            data = stream.read(MAX_SOURCE + 1)
        if len(data) > MAX_SOURCE:
            raise ValueError('Source exceeds 8 MiB; use a narrower source unit')
        key = str(path)
        digest = hashlib.sha256(data).hexdigest()
        if self._opened_documents.get(key) == digest:
            return
        uri = path.as_uri()
        if key in self._opened_documents:
            self._send_notification('textDocument/didClose', {'textDocument': {'uri': uri}})
        self.diagnostics.pop(uri, None)
        self._versions[key] = self._versions.get(key, 0) + 1
        self._send_notification('textDocument/didOpen', {'textDocument': {
            'uri': uri, 'languageId': 'verilog', 'version': self._versions[key],
            'text': data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')}})
        self._opened_documents[key] = digest

    def _normalize_locations(self, locations):
        if isinstance(locations, dict):
            locations = [locations]
        result = []
        for loc in locations or []:
            p = Path(self._uri_to_file(loc.get('uri', loc.get('targetUri')))).resolve()
            if not self._allowed_source(p):
                raise ValueError('LSP returned a location outside the checkout')
            result.append({'file': str(p), 'range': loc.get('range', loc.get('targetSelectionRange', loc.get('targetRange', {})))})
        return result

    @serialized
    def _at(self, method, file_path, line, column, **extra):
        if line < 0 or column < 0:
            raise ValueError('LSP positions are zero-based nonnegative integers')
        self._ensure_document_open(file_path)
        return self._send_message(method, {'textDocument': {'uri': self._file_to_uri(file_path)},
                                           'position': {'line': line, 'character': column}, **extra})

    @serialized
    def go_to_definition(self, file_path, line, column):
        return self._normalize_locations(self._at('textDocument/definition', file_path, line, column))

    @serialized
    def find_references(self, file_path, line, column, include_declaration=True):
        references = self._normalize_locations(self._at(
            'textDocument/references', file_path, line, column,
            context={'includeDeclaration': include_declaration}))
        definitions = self.go_to_definition(file_path, line, column)
        def identity(location):
            return json.dumps(location, sort_keys=True)
        declaration_keys = {identity(location) for location in definitions}
        candidates = references + definitions if include_declaration else [
            location for location in references if identity(location) not in declaration_keys]
        unique = set()
        result = []
        for location in candidates:
            key = identity(location)
            if key not in unique:
                unique.add(key)
                result.append(location)
        return result

    @serialized
    def document_symbol(self, file_path, refresh=False):
        self._ensure_document_open(file_path)
        key = str(Path(file_path).resolve())
        digest = self._opened_documents[key]
        cached = self._symbol_cache.pop(key, None)
        if cached:
            self._symbol_cache_bytes -= cached[2]
            if not refresh and cached[0] == digest:
                self._symbol_cache[key] = cached
                self._symbol_cache_bytes += cached[2]
                return cached[1]
        symbols = self._send_message('textDocument/documentSymbol', {
            'textDocument': {'uri': self._file_to_uri(file_path)}}) or []
        size = len(json.dumps(symbols, ensure_ascii=False).encode('utf-8'))
        if size <= MAX_SYMBOL_CACHE_BYTES:
            while self._symbol_cache and (len(self._symbol_cache) >= MAX_SYMBOL_CACHE_DOCUMENTS
                                          or self._symbol_cache_bytes + size > MAX_SYMBOL_CACHE_BYTES):
                _, evicted = self._symbol_cache.popitem(last=False)
                self._symbol_cache_bytes -= evicted[2]
            self._symbol_cache[key] = (digest, symbols, size)
            self._symbol_cache_bytes += size
        return symbols

    @serialized
    def document_symbols_page(self, file_path, offset=0, limit=40, name_filter='', expected_snapshot=None):
        symbols = self.document_symbol(file_path)
        key = str(Path(file_path).resolve())
        cached = self._symbol_cache.get(key)
        if cached and len(cached) > 3:
            prepared = cached[3]
        else:
            prepared = _PreparedSymbols(flatten_symbols(symbols))
            if cached and cached[2] + prepared.size <= MAX_SYMBOL_CACHE_BYTES:
                self._symbol_cache.pop(key)
                self._symbol_cache_bytes -= cached[2]
                size = cached[2] + prepared.size
                while self._symbol_cache and self._symbol_cache_bytes + size > MAX_SYMBOL_CACHE_BYTES:
                    _, evicted = self._symbol_cache.popitem(last=False)
                    self._symbol_cache_bytes -= evicted[2]
                self._symbol_cache[key] = (cached[0], symbols, size, prepared)
                self._symbol_cache_bytes += size
        if name_filter:
            needle = name_filter.casefold()
            return page('symbols', [s for s in prepared.items if needle in s['name'].casefold()],
                        offset, limit, expected_snapshot)
        return page('symbols', prepared, offset, limit, expected_snapshot)

    @serialized
    def get_diagnostics(self, file_path):
        self._ensure_document_open(file_path)
        uri = self._file_to_uri(file_path)
        version = self._versions[str(Path(file_path).resolve())]
        diagnostic = self.diagnostics.get(uri)
        needs_barrier = (diagnostic is None
                         or diagnostic.get('version', version) != version)
        if needs_barrier:
            self.document_symbol(file_path, refresh=True)
            diagnostic = self.diagnostics.get(uri)
        if diagnostic is None or ('version' in diagnostic and diagnostic['version'] != version):
            return {'state': 'pending', 'items': [], 'version': version}
        return {'state': 'reported', 'items': diagnostic.get('diagnostics', []), 'version': version,
                'versioned': 'version' in diagnostic}

    @serialized
    def configure_index(self, filelist_path):
        manifest = Path(filelist_path).resolve()
        if not manifest.is_relative_to(self.root):
            raise ValueError('Filelist must be an explicitly selected file inside the checkout')
        with manifest.open('rb') as f:
            raw = f.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('Filelist exceeds 1 MiB')
        paths = []
        seen = set()
        for line in raw.decode('utf-8').splitlines():
            entry = line.strip()
            if not entry or entry.startswith('#'):
                continue
            if entry.startswith(('-', '+')):
                raise ValueError('Expected a plain source list, not simulator flags or nested filelists')
            p = (manifest.parent / entry).resolve()
            if not p.is_relative_to(self.root):
                raise ValueError('Indexed source escapes the checkout: ' + entry[:200])
            self._source(p)
            if p not in seen:
                paths.append(p)
                seen.add(p)
        if not paths or len(paths) > 20000:
            raise ValueError('Expected 1..20000 source files')
        self.index_artifacts = {}
        self.index_sources = set()
        self.compile_manifest = None
        self._ordered_sources = list(paths)
        return self._install_index(paths, {'filelist': str(manifest), 'sha256': hashlib.sha256(raw).hexdigest(),
                                           'authority': 'explicit_subset', 'full_tb': False})

    def _install_index(self, paths, metadata):
        self.stop()
        if self._index_temp:
            self._index_temp.cleanup()
        self._index_temp = tempfile.TemporaryDirectory(prefix='soc-lsp-index-')
        effective = Path(self._index_temp.name) / 'verible.filelist'
        effective.write_text('\n'.join(str(p) for p in paths) + '\n', encoding='utf-8')
        self.index = {**metadata, 'sources': len(paths), 'effective_filelist': str(effective)}
        self.start()
        return self.index_status()

    @serialized
    def configure_sys_tb_index(self):
        """Consume project-configured Bazel testbench outputs; never infer authority from a plain filelist."""
        bazel_label = self.bazel_target
        if not isinstance(bazel_label, str) or not re.fullmatch(r'//[A-Za-z0-9_./-]+:[A-Za-z0-9_.-]+', bazel_label):
            raise ValueError('Set bazel_target to an explicit //package:target in .claude/soc-lsp.json')
        package, artifact_stem = bazel_label[2:].split(':')
        if any(part in ('', '.', '..') for part in package.split('/')) or artifact_stem in ('.', '..'):
            raise ValueError('Invalid Bazel target path')
        base = self.root / 'bazel-bin' / package
        artifacts = {}
        def read(name):
            path = base / name
            with path.open('rb') as stream:
                raw = stream.read(MAX_FRAME + 1)
            if len(raw) > MAX_FRAME:
                raise ValueError('Generated artifact exceeds 16 MiB: ' + name)
            artifacts[str(path)] = hashlib.sha256(raw).hexdigest()
            return raw.decode('utf-8')
        inventory = read((artifact_stem + '_compile_inputs.txt'))
        mapping = read((artifact_stem + '.runfiles_manifest'))
        args_text = read((artifact_stem + '_compile_args.f'))
        digest = read((artifact_stem + '_compile_inputs.sha256')).strip()
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Invalid generated compile-input digest')
        runfiles = {}
        for line in mapping.splitlines():
            if line.startswith(' '):
                raise ValueError('Escaped Bazel runfiles records are not supported')
            key, sep, target = line.partition(' ')
            if not sep or not Path(target).is_absolute():
                raise ValueError('Expected an absolute Bazel runfiles mapping')
            if key in runfiles and runfiles[key] != target:
                raise ValueError('Conflicting runfiles mapping')
            runfiles[key] = target
        paths, seen, ignored, extra_hdl = [], set(), {}, {}
        for line in inventory.splitlines():
            kind, sep, name = line.partition('\t')
            if not sep or kind not in ('source', 'filelist', 'runfile'):
                raise ValueError('Invalid generated compile-input inventory record')
            if kind == 'filelist':
                continue
            suffix = Path(name).suffix.lower()
            if suffix not in SV_SUFFIXES:
                bucket = suffix or '(none)'
                ignored[bucket] = ignored.get(bucket, 0) + 1
                if suffix in EXTRA_HDL_SUFFIXES:
                    extra_hdl[bucket] = extra_hdl.get(bucket, 0) + 1
                continue
            target = runfiles.get('__main__/' + name)
            if target is None:
                raise ValueError('Generated source missing from runfiles mapping: ' + name[:200])
            path = Path(target).resolve()
            if not path.is_file():
                raise ValueError('Generated source is unavailable: ' + name[:200])
            if path not in seen:
                paths.append(path)
                seen.add(path)
        if not paths or len(paths) > 20000:
            raise ValueError('Expected 1..20000 generated SV sources')
        parsed_args = parse_compile_args(args_text, base_dir=base, root=self.root, runfiles=runfiles)
        encrypted_hints = sum(p.suffix.lower() in ENCRYPTED_SUFFIXES for p in paths)
        self.compile_manifest = {
            **parsed_args,
            'compile_inputs_digest': digest,
            'encrypted_suffix_count': encrypted_hints,
            'extra_hdl_candidates': extra_hdl,
        }
        self._ordered_sources = list(paths)
        self.index_artifacts = artifacts
        self.index_sources = seen
        return self._install_index(paths, {
            'authority': 'bazel_generated_compile_inventory', 'target': bazel_label,
            'generation_command': 'bazel build ' + bazel_label,
            'filelist': str(base / (artifact_stem + '_compile_inputs.txt')),
            'sha256': artifacts[str(base / (artifact_stem + '_compile_inputs.txt'))],
            'compile_inputs_digest': digest, 'excluded_input_extensions': ignored,
            'external_sources': sum(not p.is_relative_to(self.root) for p in paths),
            'build_freshness': 'not_verified_run_bazel_build_to_refresh',
            'full_tb': False, 'coverage': 'all_supported_SV_entries_in_generated_inventory',
        })

    @serialized
    def index_status(self):
        current = False
        if self.index:
            try:
                expected = self.index_artifacts or {self.index['filelist']: self.index['sha256']}
                current = True
                for path, sha in expected.items():
                    with Path(path).open('rb') as stream:
                        raw = stream.read(MAX_FRAME + 1)
                    current = current and len(raw) <= MAX_FRAME and hashlib.sha256(raw).hexdigest() == sha
            except OSError:
                current = False
        manifest_summary = None
        if self.compile_manifest:
            manifest_summary = {
                'include_dirs': len(self.compile_manifest['include_dirs']),
                'defines': len(self.compile_manifest['defines']),
                'lib_dirs': len(self.compile_manifest['lib_dirs']),
                'lib_files': len(self.compile_manifest['lib_files']),
                'top_modules': list(self.compile_manifest['top_modules']),
                'encrypted_suffix_count': self.compile_manifest['encrypted_suffix_count'],
                'extra_hdl_candidates': self.compile_manifest['extra_hdl_candidates'],
                'unsupported_flags_count': len(self.compile_manifest['unsupported_flags']),
            }
        return {'root': str(self.root), 'configured': self.index is not None, 'manifest_current': current,
                'index': {k: v for k, v in (self.index or {}).items() if k != 'effective_filelist'},
                'compile_manifest': manifest_summary,
                'default_filelist_present': (self.root / 'verible.filelist').is_file(),
                'capabilities': self.capabilities,
                'symbol_cache': {'documents': len(self._symbol_cache), 'bytes': self._symbol_cache_bytes},
                'workspace_index': self.workspace_index.stats(),
                'pyslang_backend': self.pyslang.status(),
                'limitation': 'Frontend/source analysis only; dynamic UVM factory behavior, simulation, synthesis, CDC and VCS sign-off require EDA runtime evidence.'}


lsp_bridge = None


def get_lsp_bridge(file_path=None, *, start_server=True):
    global lsp_bridge
    if lsp_bridge is None:
        lsp_bridge = VeribleLSPBridge()
    if file_path and not lsp_bridge._allowed_source(Path(file_path).resolve()):
        raise ValueError('Source is outside the fixed checkout root')
    if start_server:
        lsp_bridge.start()
    return lsp_bridge


mcp = FastMCP('verible-lsp')


@mcp.tool()
def index_status() -> str:
    """Check root, selected source manifest, compile_manifest summary, workspace_index, pyslang availability, and server capabilities."""
    return json.dumps(get_lsp_bridge().index_status())


@mcp.tool()
def configure_index(filelist_path: str) -> str:
    """Index an explicit partial plain SV list. For SoC use configure_sys_tb_index and Bazel sys_tb outputs; verible.filelist is not authoritative."""
    return json.dumps(get_lsp_bridge(start_server=False).configure_index(filelist_path))


@mcp.tool()
def configure_sys_tb_index() -> str:
    """Index outputs of the bazel_target configured in .claude/soc-lsp.json using its full compile inventory, compile_args manifest, and runfiles map. Read-only; does not run Bazel or simulation."""
    return json.dumps(get_lsp_bridge(start_server=False).configure_sys_tb_index())


@mcp.tool()
def document_symbols(file_path: str, offset: int = 0, limit: int = 40, name_filter: str = '', expected_snapshot: str = '') -> str:
    """Return a flat module/class/task/function outline with parent names and zero-based ranges; paginate using next_offset and snapshot."""
    return get_lsp_bridge(file_path).document_symbols_page(file_path, offset, limit, name_filter, expected_snapshot)


@mcp.tool()
def go_to_definition(file_path: str, line: int, column: int, offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Resolve a symbol at a zero-based LSP position. Cross-file completeness depends on the selected index; empty does not prove absence."""
    bridge = get_lsp_bridge(file_path)
    return page('locations', bridge.go_to_definition(file_path, line, column), offset, limit, expected_snapshot)


@mcp.tool()
def find_references(file_path: str, line: int, column: int, include_declaration: bool = True, offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Return bounded reference locations at a zero-based position. Request further pages only when needed; index gaps are not proof of no references."""
    bridge = get_lsp_bridge(file_path)
    return page('references', bridge.find_references(file_path, line, column, include_declaration), offset, limit, expected_snapshot)


@mcp.tool()
def get_diagnostics(file_path: str, offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Return current Verible syntax/style diagnostics. pending means unavailable, not zero errors; these are not VCS or DV pass evidence."""
    result = get_lsp_bridge(file_path).get_diagnostics(file_path)
    return page('diagnostics', result.pop('items'), offset, limit, expected_snapshot, **result)


@mcp.tool()
def hover(file_path: str, line: int, column: int) -> str:
    """Return bounded symbol documentation if the installed Verible advertises hover support."""
    bridge = get_lsp_bridge(file_path)
    if not bridge.capabilities.get('hoverProvider'):
        return json.dumps({'supported': False, 'reason': 'Installed server does not advertise hover'})
    result = bridge._at('textDocument/hover', file_path, line, column)
    return page('hover', [result] if result else [])


@mcp.tool()
def workspace_symbols(query: str = '', kind: str = '', scope_prefix: str = '', offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Tier-1 incremental workspace-wide declaration search (module, interface, package, program, class/extends, typedef, task, function) without launching Verible or elaboration."""
    bridge = get_lsp_bridge(start_server=False)
    hits = bridge.workspace_index.query(bridge._active_sources(), query=query, kind=kind, scope_prefix=scope_prefix)
    return page('symbols', hits, offset, limit, expected_snapshot, tier='workspace_index', scope_prefix=scope_prefix)


@mcp.tool()
def search_uvm_patterns(pattern_type: str, query: str = '', scope_prefix: str = '', offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Tier-1 DV/UVM structural search. pattern_type: class_hierarchy, config_db, factory_override, virtual_interface, or ral_path."""
    bridge = get_lsp_bridge(start_server=False)
    hits = scan_uvm_patterns(bridge._active_sources(), bridge.root, pattern_type, query=query, scope_prefix=scope_prefix)
    return page('matches', hits, offset, limit, expected_snapshot, pattern_type=pattern_type, scope_prefix=scope_prefix)


@mcp.tool()
def rtl_hierarchy(top_module: str = '', scope_prefix: str = '', files_json: str = '', max_depth: int = 3, offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Tier-3 optional pyslang elaborated instance hierarchy for a scoped set of files or subsystem. Reuses Bazel CompileManifest include_dirs/defines."""
    bridge = get_lsp_bridge(start_server=False)
    files, include_dirs, defines, top_modules = bridge._resolve_scope_inputs(scope_prefix, files_json, top_module)
    items, meta = bridge.pyslang.get_hierarchy(files, include_dirs, defines, top_modules, max_depth=max_depth)
    if items is None:
        return json.dumps(meta)
    return page('instances', items, offset, limit, expected_snapshot, **meta)


@mcp.tool()
def instance_connections(instance_path: str, top_module: str = '', scope_prefix: str = '', files_json: str = '', offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Tier-3 optional pyslang port bindings for one elaborated instance path."""
    bridge = get_lsp_bridge(start_server=False)
    files, include_dirs, defines, top_modules = bridge._resolve_scope_inputs(scope_prefix, files_json, top_module)
    items, meta = bridge.pyslang.get_instance_connections(instance_path, files, include_dirs, defines, top_modules)
    if items is None:
        return json.dumps(meta)
    return page('connections', items, offset, limit, expected_snapshot, **meta)


@mcp.tool()
def trace_connectivity(signal_name: str, direction: str = 'both', max_hops: int = 3, top_module: str = '', scope_prefix: str = '', files_json: str = '', offset: int = 0, limit: int = 40, expected_snapshot: str = '') -> str:
    """Tier-3 optional pyslang bounded structural driver/load trace across assignments and port bindings (not simulation/CDC/formal sign-off)."""
    bridge = get_lsp_bridge(start_server=False)
    files, include_dirs, defines, top_modules = bridge._resolve_scope_inputs(scope_prefix, files_json, top_module)
    items, meta = bridge.pyslang.trace_connectivity(signal_name, direction, max_hops, files, include_dirs, defines, top_modules)
    if items is None:
        return json.dumps(meta)
    return page('edges', items, offset, limit, expected_snapshot, **meta)


@mcp.tool()
def diagnostics_summary(scope_prefix: str = '', files_json: str = '', top_module: str = '', max_codes: int = 40) -> str:
    """Tier-3 optional pyslang diagnostic summary grouped by code with counts and sample excerpts."""
    bridge = get_lsp_bridge(start_server=False)
    files, include_dirs, defines, top_modules = bridge._resolve_scope_inputs(scope_prefix, files_json, top_module)
    return json.dumps(bridge.pyslang.summarize_diagnostics(files, include_dirs, defines, top_modules, max_codes=max_codes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sse', action='store_true')
    args = parser.parse_args()
    try:
        mcp.run(transport='sse' if args.sse else 'stdio')
    finally:
        if lsp_bridge:
            lsp_bridge.stop()
            if lsp_bridge._index_temp:
                lsp_bridge._index_temp.cleanup()


if __name__ == '__main__':
    main()
