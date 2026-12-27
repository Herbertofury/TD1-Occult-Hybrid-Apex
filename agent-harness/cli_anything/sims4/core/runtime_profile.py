"""Bounded opt-in native game-thread profiling through the existing receiver.

All transports derive from the shared registry. Start and stop require the
existing live grant and one retained dispatch ID; status is read-only.
"""
from __future__ import annotations

import math
import ntpath
import re

from pydantic_core import core_schema

from .live import _Session, _revision


class ProfileSeconds(int):
    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        return core_schema.int_schema(strict=True, ge=1, le=30)


class ProfilePid(int):
    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        return core_schema.int_schema(strict=True, ge=1, le=0xffffffff)


class ProfileLabel(str):
    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        return core_schema.str_schema(strict=True, min_length=1, max_length=80,
                                      pattern=r'^[A-Za-z0-9][A-Za-z0-9_. -]{0,79}$')


class ProfileRevision(str):
    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        return core_schema.str_schema(strict=True, pattern=r'^[0-9a-f]{64}$', min_length=64, max_length=64)


def _validate(kind, value):
    from pydantic import TypeAdapter
    TypeAdapter(kind).validate_python(value, strict=True)


def _number(value, *, integer=False):
    if (type(value) not in ((int,) if integer else (int, float)) or
            not math.isfinite(value) or not 0 <= value <= 1e15):
        raise ValueError('Native profiler returned an invalid bounded counter.')
    return value


def _rows(value):
    if not isinstance(value, list) or len(value) > 80:
        raise ValueError('Native profiler returned an oversized row inventory.')
    result = []
    for row in value:
        if not isinstance(row, dict):
            raise ValueError('Native profiler row is unavailable.')
        name, path = row.get('name'), row.get('file')
        if type(name) is not str or len(name) > 2048 or type(path) is not str or len(path) > 4096:
            raise ValueError('Native profiler source identity exceeds its bound.')
        # cProfile includes internal absolute game/development paths. Public
        # interfaces expose only a filename; full originals remain local.
        file = ntpath.basename(path.replace('\\', '/'))
        if len(file) > 240 or any(ord(c) < 32 for c in file):
            raise ValueError('Native profiler filename is invalid.')
        safe_name = name[:240]
        if any(c in safe_name for c in ('/', '\\', ':')) or any(ord(c) < 32 for c in safe_name):
            safe_name = '[private function name]'
        result.append(dict(name=safe_name, file=file,
            line=_number(row.get('line'), integer=True), calls=_number(row.get('calls'), integer=True),
            recursive_calls=_number(row.get('recursive_calls'), integer=True),
            self_ms=_number(row.get('self_ms')), cumulative_ms=_number(row.get('cumulative_ms'))))
    return result


def _session(ctx, expected_pid):
    _validate(ProfilePid, expected_pid)
    session = _Session(ctx)
    if session.identity.get('pid') != expected_pid:
        raise ValueError('The profiling game PID changed. Inspect the paired session again.')
    return session


def _uncertain(raw, session):
    uid = (raw.get('request_id') if isinstance(raw, dict) else None) or session.owner_id
    return dict(ok=False, outcome='profile-request-unresolved', retry_safe=False,
        request_id=uid if isinstance(uid, str) and re.fullmatch('[a-f0-9]{32}', uid) else None,
        request_state='unresolved', message='Profiling completion is uncertain. Retain the native request ID; do not repeat the action.')


def _request(session, operation, **args):
    raw = session.request('test_profile', test=True, value=dict(operation=operation, **args))
    if (not isinstance(raw, dict) or raw.get('request_state') != 'completed' or
            not re.fullmatch('[a-f0-9]{32}', str(raw.get('request_id', '')))):
        return _uncertain(raw, session)
    try:
        session.transport('/api/bridge')  # Independent post-request PID/script/profile readback.
    except (ValueError, RuntimeError, OSError, TypeError, KeyError):
        return _uncertain(raw, session)
    if raw.get('ok') is not True:
        return dict(ok=False, outcome='profile-refused', request_id=raw['request_id'], request_state='failed',
                    retry_safe=False, message='The native profiler refused this request. Inspect status before another action.')
    try:
        return _project(raw, session)
    except (ValueError, TypeError, KeyError, OverflowError):
        return _uncertain(raw, session)


def _project(raw, session):
    state = raw.get('state')
    if state not in ('idle', 'running', 'completed', 'failed'):
        raise ValueError('Native profiler returned an unknown state.')
    public = dict(ok=True, state=state, request_id=raw['request_id'], request_state='completed',
        runtime=dict(pid=session.identity['pid'], script_sha256=session.identity['script_sha256'], generation=session.generation))
    if state != 'idle':
        _validate(ProfileLabel, raw.get('label'))
        public['label'] = raw['label']
    for name in ('seconds', 'remaining_seconds', 'elapsed_seconds'):
        if name in raw:
            public[name] = _number(raw[name])
    for name in ('game_thread_only', 'profiling_overhead_present', 'appearance_written', 'save_submitted'):
        if name in raw:
            if type(raw[name]) is not bool or name in ('appearance_written', 'save_submitted') and raw[name]:
                raise ValueError('Native profiler ownership/no-write evidence differs.')
            public[name] = raw[name]
    if state == 'completed':
        if raw.get('game_thread_only') is not True or any(raw.get(n) is not False for n in ('appearance_written', 'save_submitted')):
            raise ValueError('Native completed profile omitted its game-thread/no-write evidence.')
        public.update(top_self=_rows(raw.get('top_self')), top_cumulative=_rows(raw.get('top_cumulative')),
                      source_paths_minimized=True)
    public['revision'] = _revision(session.generation, state, public.get('label'))
    return public


def register(api, ctx):
    @api.operation('apex_profile_status')
    def status(expected_pid: ProfilePid) -> dict:
        """Read one exact paired game's bounded profiler status; source rows expose filenames only."""
        return _request(_session(ctx, expected_pid), 'status')

    @api.operation('apex_profile_start', scope='live')
    def start(expected_pid: ProfilePid, seconds: ProfileSeconds, label: ProfileLabel) -> dict:
        """Start one 1–30 second game-thread profile, with live grant and unique dispatch ID. Native core ticks stop it automatically."""
        _validate(ProfileSeconds, seconds)
        _validate(ProfileLabel, label)
        session = _session(ctx, expected_pid)
        before = _request(session, 'status')
        if before.get('ok') is not True:
            return before
        if before['state'] not in ('idle', 'completed'):
            raise ValueError('A profiling sample is active or failed. Inspect it before starting another.')
        result = _request(session, 'start', seconds=seconds, label=label)
        if result.get('ok') is True and (result['state'] != 'running' or result.get('label') != label or result.get('seconds') != seconds):
            return _uncertain(result, session)
        return result

    @api.operation('apex_profile_stop', scope='live')
    def stop(expected_pid: ProfilePid, expected_label: ProfileLabel, expected_revision: ProfileRevision) -> dict:
        """Stop only the observed running label/revision on the paired PID. Auto-completed samples return readback without another stop."""
        _validate(ProfileLabel, expected_label)
        _validate(ProfileRevision, expected_revision)
        session = _session(ctx, expected_pid)
        before = _request(session, 'status')
        if before.get('ok') is not True:
            return before
        if before.get('label') != expected_label or expected_revision != _revision(session.generation, 'running', expected_label):
            raise ValueError('The observed profiler label/revision differs; no stop submitted.')
        if before['state'] == 'completed':
            return dict(before, stop_submitted=False, already_completed=True)
        if before['state'] != 'running':
            raise ValueError('No matching running sample; no stop submitted.')
        result = _request(session, 'stop')
        if result.get('ok') is True and (result['state'] != 'completed' or result.get('label') != expected_label):
            return _uncertain(result, session)
        return dict(result, stop_submitted=True)
