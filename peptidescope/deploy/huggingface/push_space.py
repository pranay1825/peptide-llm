#!/usr/bin/env python3
"""Deploy PeptideScope to a Hugging Face Space.

  python deploy/huggingface/push_space.py all       # first deployment (or everything again)
  python deploy/huggingface/push_space.py code      # after changing the app code
  python deploy/huggingface/push_space.py users     # after changing Space accounts
  python deploy/huggingface/push_space.py settings  # after editing space.env
  python deploy/huggingface/push_space.py models    # re-upload the model files
  python deploy/huggingface/push_space.py status

Two repos are used:
  PRIVATE_REPO (private model repo): models/ (encoder, FAISS index, KG) and code/ (the app)
  SPACE (public Space): only Dockerfile + README.md; the build downloads PRIVATE_REPO

Settings and secrets come from deploy/huggingface/space.env (not committed; see
space.env.example), including HF_TOKEN, a Hugging Face token with write access (or sign in
with `hf auth login` instead). Accounts come from deploy/huggingface/space_users.json:
  USERS_FILE=deploy/huggingface/space_users.json python scripts/manage_users.py add alice
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values
from huggingface_hub import CommitOperationAdd, HfApi, get_token

HERE = Path(__file__).resolve().parent
APP = HERE.parent.parent
SPACE_ENV = HERE / "space.env"
USERS = HERE / "space_users.json"
CODE_PATTERNS = ["app/*", "scripts/*", "pyproject.toml", "uv.lock", "start.sh"]
IGNORE = ["*/__pycache__/*", "*.pyc"]

# Space variables (visible in the Space settings) vs secrets (hidden)
VARIABLES = ["LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL", "LLM_MAX_TOKENS", "NCBI_EMAIL",
             "QUERIES_PER_HOUR", "SESSION_HOURS", "TOP_K"]
SECRETS = ["LLM_API_KEY", "SECRET_KEY", "NCBI_API_KEY"]


def load_config():
    if not SPACE_ENV.exists():
        sys.exit(f"Create {SPACE_ENV} first (copy space.env.example and fill it in).")
    cfg = {k: (v or "").strip() for k, v in dotenv_values(SPACE_ENV).items()}
    if not cfg.get("LLM_PROVIDER"):
        # no Groq (or other) key: use Hugging Face's own inference with the Space's HF_TOKEN
        cfg["LLM_PROVIDER"] = "groq" if cfg.get("LLM_API_KEY") else "huggingface"
    if not cfg.get("SECRET_KEY"):
        # generated once and kept in space.env, so sessions survive redeploys
        cfg["SECRET_KEY"] = secrets.token_urlsafe(32)
        with open(SPACE_ENV, "a") as f:
            f.write(f"\nSECRET_KEY={cfg['SECRET_KEY']}\n")
    return cfg


def names(api, cfg):
    user = api.whoami()["name"]
    space = cfg.get("SPACE") or f"{user}/peptidescope"
    private = cfg.get("PRIVATE_REPO") or f"{user}/peptidescope-private"
    return space, private


def model_files():
    env = dotenv_values(APP / ".env")
    kg = os.environ.get("KG_SQLITE") or str(Path.home() / "peptide_models/kg.sqlite")
    files = {
        "models/best_finetuned_encoder.pt": env.get("ENCODER_CHECKPOINT"),
        "models/vector_db/swissprot_finetuned.faiss": env.get("FAISS_INDEX"),
        "models/vector_db/ids.json": env.get("FAISS_IDS"),
        "models/vector_db/seq_hashes.npy": env.get("SEQ_HASHES") or (
            env.get("FAISS_IDS") and str(Path(env["FAISS_IDS"]).with_name("seq_hashes.npy"))),
        "models/kg.sqlite": kg,
    }
    for dest, src in files.items():
        if not src or not Path(src).is_file():
            sys.exit(f"Missing {dest}: {src!r} (paths come from .env; KG from scripts/build_kg_sqlite.py,"
                     " seq_hashes.npy from scripts/build_seq_hashes.py)")
    return files


def push_models(api, private):
    ops = [CommitOperationAdd(path_in_repo=d, path_or_fileobj=s) for d, s in model_files().items()]
    print(f"Uploading {len(ops)} model files (~1.3 GB) to {private} ...")
    info = api.create_commit(private, operations=ops, commit_message="Upload model files")
    return info.oid


def push_code(api, private):
    info = api.upload_folder(repo_id=private, folder_path=APP, path_in_repo="code",
                             allow_patterns=CODE_PATTERNS, ignore_patterns=IGNORE,
                             delete_patterns="*", commit_message="Upload app code")
    print(f"Uploaded app code to {private}/code")
    return info.oid


def users_json():
    if not USERS.exists():
        password = secrets.token_urlsafe(9)
        subprocess.run([sys.executable, str(APP / "scripts/manage_users.py"), "add", "admin", "--admin",
                        "--password", password], env={**os.environ, "USERS_FILE": str(USERS)}, check=True)
        print(f"\n  Space account created: admin / {password}   <- keep it; it is not shown again\n")
    users = json.loads(USERS.read_text())
    if not users:
        sys.exit(f"{USERS} has no accounts; nobody could sign in.")
    return json.dumps(users, separators=(",", ":"))


def apply_settings(api, space, private, cfg, revs=None):
    api.add_space_secret(space, "HF_TOKEN", cfg.get("SPACE_READ_TOKEN") or api.token or get_token(),
                         description="read access to the private model repo, used at build time")
    for k in SECRETS:
        if cfg.get(k):
            api.add_space_secret(space, k, cfg[k])
    api.add_space_secret(space, "USERS_JSON", users_json(), description="accounts (bcrypt hashes)")
    api.add_space_variable(space, "PRIVATE_REPO", private)
    for k in VARIABLES:
        if cfg.get(k):
            api.add_space_variable(space, k, cfg[k])
    for k, v in (revs or {}).items():
        api.add_space_variable(space, k, v)


def status(api, space):
    rt = api.get_space_runtime(space)
    user, name = space.split("/")
    host = f"{user}-{name}".lower().replace("_", "-").replace(".", "-")
    print(f"Space:   https://huggingface.co/spaces/{space}\nApp URL: https://{host}.hf.space\n"
          f"Stage:   {rt.stage}   hardware: {rt.hardware}")
    if getattr(rt, "raw", {}).get("errorMessage"):
        print("Error:  ", rt.raw["errorMessage"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["all", "code", "models", "users", "settings", "status"])
    step = p.parse_args().step

    cfg = load_config()
    token = cfg.get("HF_TOKEN") or get_token()
    if not token:
        sys.exit(f"No Hugging Face token: paste one into HF_TOKEN in {SPACE_ENV}")
    api = HfApi(token=token)
    space, private = names(api, cfg)
    if step == "status":
        return status(api, space)

    public = cfg.get("SPACE_PRIVATE", "false").lower() != "true"
    api.create_repo(private, repo_type="model", private=True, exist_ok=True)
    api.create_repo(space, repo_type="space", space_sdk="docker", private=not public, exist_ok=True)

    revs = {}
    if step == "models" or (step == "all" and not api.file_exists(private, "models/kg.sqlite")):
        revs["MODELS_REV"] = push_models(api, private)
    if step in ("all", "code"):
        revs["CODE_REV"] = push_code(api, private)
    if step in ("all", "code", "models", "users", "settings"):
        apply_settings(api, space, private, cfg, revs)
    if step == "all":
        api.upload_folder(repo_id=space, repo_type="space", folder_path=HERE / "space",
                          commit_message="Space: Dockerfile and README")
    # rebuild so the Dockerfile downloads the new revisions (and picks up new secrets)
    api.restart_space(space, factory_reboot=True)
    print("Rebuilding the Space (about 5-10 minutes). Check progress with: push_space.py status")
    status(api, space)


if __name__ == "__main__":
    main()
