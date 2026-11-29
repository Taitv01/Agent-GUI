"""Local execution safeguards, not a cross-platform OS sandbox."""
import os
import signal
import subprocess
from urllib.parse import urlsplit

# Only known runtime and provider settings are forwarded. Login files in HOME remain readable.
_RUNTIME = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "HOME", "USERPROFILE",
            "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "TEMP", "TMP",
            "TMPDIR", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TERM", "USER", "USERNAME",
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "SSL_CERT_FILE",
            "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "VIRTUAL_ENV",
            "NUMBER_OF_PROCESSORS", "OS", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE"}
_PROVIDER = {
    "codex": {"OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_HOME"},
    "claude": {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
               "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "ANTHROPIC_MODEL"},
    "gemini": {"GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
               "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION", "GOOGLE_GENAI_USE_VERTEXAI",
               "GEMINI_CLI_HOME"},
    "agy": {"AGY_HOME"},
    "glm": set(),
}


def scoped_environment(provider, source):
    allowed = _RUNTIME | _PROVIDER[provider]
    return {k: v for k, v in source.items() if k.upper() in allowed}


def validate_https_endpoint(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment):
        raise ValueError("Provider endpoint must be HTTPS without embedded credentials, query or fragment")
    return url


def process_group_options(hard_timeout):
    if not hard_timeout:
        return {}
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def stop_process_tree(proc):
    """Best effort: escaped descendants are not contained. Never report a successful task."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=True)
        except (OSError, subprocess.SubprocessError):
            if proc.poll() is None:
                proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        # Also reap same-group children when the leader already exited.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait(timeout=10)


def redact(text, secrets):
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text


def keyring_backend():
    try:
        import keyring
    except ImportError:
        raise RuntimeError("Install agent-gui[vault] and configure a system keyring first") from None
    backend = keyring.get_keyring()
    # Do not silently use plaintext fallback or fail backend.
    if backend.__class__.__module__.startswith(("keyring.backends.fail", "keyring.backends.null",
                                                 "keyrings.alt", "keyring.backends.chainer")):
        raise RuntimeError("Configure a supported OS credential vault, not a fallback keyring")
    return keyring


def vault_get():
    return keyring_backend().get_password("agent-gui", "glm") or ""


def vault_set(secret):
    vault = keyring_backend()
    vault.set_password("agent-gui", "glm", secret)
    if vault.get_password("agent-gui", "glm") != secret:
        raise RuntimeError("Credential vault verification failed")
