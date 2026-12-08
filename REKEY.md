# NAS credentials and fresh compute identities

The migration ciphertexts are re-encrypted and verified as of 23 October 2026.
This tree contains the completed recipient change. Deployment and actual NAS
credential delivery remain separate steps.

## Completed operator recipient change

All 18 operator ciphertexts retain Tom's admin recovery recipient. Their final
host recipients are:

| Ciphertext | Host recipients, in addition to admin |
| --- | --- |
| `ssh-user-key`, `tom-password-hash` | NAS and Zenbook |
| `atticd-server-token`, `substrate-floor-token`, `substrate-link-token-strix` | NAS |
| `soundcloud-cookies`, `youtube-music-cookies`, `navidrome-credentials` | NAS |
| `immich-api-key`, `printer-admin`, `gh-hosts`, `wrangler-config` | NAS |
| `cloudflare-api-token`, `qwencloud-token`, `openrouter-token` | NAS |
| `codex-auth`, `huggingface-token` | NAS |

Added 2026-11-03 for dsh's free lanes (`docs/free-lanes.md`), encrypted to
admin and the NAS host key like the brain-only rows above; each file holds one
account's key and the dsh wrapper reads one per run (`DSH_KEY_SLOT`):

| Ciphertext | Host recipients, in addition to admin |
| --- | --- |
| `gemini-api-key-1`, `gemini-api-key-2`, `gemini-api-key-3` (AI Studio, three Google accounts) | NAS |
| `opencode-zen-key-1` (GitHub-linked org), `opencode-zen-key-2`, `-3`, `-4` (Google-linked orgs) | NAS |
| `groq-api-key-1`, `-2`, `-3` (three Groq accounts) | NAS |
| `mistral-api-key-1`, `-2`, `-3` (three Mistral accounts, Experiment plan) | NAS |
| `cohere-api-key-1` to `-5` (five Cohere trial keys) | NAS |
| `nvidia-api-key-1` (NVIDIA NIM) | NAS |
| `cloudflare-workers-ai-token-1`, `cloudflare-account-id` (one Workers AI token and the account id its endpoint needs; not the operator `cloudflare-api-token`) | NAS |
| `huggingface-inference-token-1` (fine-grained inference token; not the library-fetch `huggingface-token`) | NAS |
| `cerebras-api-key-1` (single key, no rotation), `vercel-ai-gateway-key-1` | NAS |
| `subq-api-key-1` to `-4` (four SubQ accounts, paid API) | NAS |
| `grok-api-key-1` (stored only; xAI rejects it as an API key, no reader) | NAS |

The previous Strix SSH **host** identity was already an authorized decryption
recipient. It was used once to decrypt and re-encrypt directly through memory.
NAS-side decryption was verified privately for every result. No delivered SSH
user key was used as an editor identity; no plaintext credential, plaintext
digest or private key was printed or written to a temporary file. Tom's admin
private key was not needed or retrieved.

Both compute hosts have fresh public SSH host identities in
`modules/mesh-registry.nix`. Private extra-files installation trees remain
outside Git in protected fleet-move staging. Install each fresh key only on its
named host. Preserve old keys in protected recovery, and do not restore the old
operator-capable coordinator identity onto fresh compute.

## QwenCloud retirement (2026-11-01)

Tom initiated account closure and requested removal of the saved key. The
QwenCloud ciphertext, recipient entry and agenix delivery are removed. The
older table above records the completed October migration, not an active
QwenCloud credential. Historical sessions and usage receipts remain.

## Compute service credential

Status 2026-11-13: Gufo TP2 is retired (#698) and its unit was removed (#536).
The ciphertext and its `secrets.nix` declaration stay as escrow only; no unit
reads it. The text below is the record of when it was made.

`secrets/gufo-tp2-control-token.age` now exists: one random scoped Gufo control
token encrypted only to admin and the two fresh compute host keys. Both private
host identities decrypted it successfully. It grants no operator, GitHub,
Cloudflare, Claude or Codex authority.

Delivery uses root-only agenix credentials. Upstream accepts the value in argv,
so a running TP2 process exposes it in process arguments; keep this token limited
to Gufo control. Hardware qualification and model staging remain required.

## Handover

- Stage tested, merged source and needed closures on NAS before compute install.
  Verify actual NAS secret delivery after activation.
- Preserve both Claude seats and shared settings. Claude OAuth has no agenix
  seed. Live Codex/GitHub/Wrangler auth wins over stale seed-once files; never
  overwrite a refreshed live credential.
- Take a final capture with harness writers quiescent. Initial online database
  captures are preservation copies, not an atomic final handover.
- Substrate is retired. Its two token ciphertexts are still declared in
  `secrets.nix` as escrow only; they enable no runner and are delivered to no
  unit.
- Keep coordinator Chrome per Tom's latest instruction. Preserve its profiles
  and encrypted NAS/admin keyring recovery escrow before firmware changes. A
  board-bound TPM blob alone cannot recover after a fresh install or PCR change.
- Future edits can use the admin recovery identity with `secrets.nix`. Optional
  DNS, Wi-Fi and operator-vault ciphertexts are unchanged.

Recipient changes do not revoke old plaintext or archived ciphertext. Protect
that archive and install fresh compute keys and declared roles, without copying
the old home back wholesale.

Atuin retired on 2026-12-03. Its ciphertext is retained only for old-history
recovery; no active secret delivery, seed, client or server references it.
