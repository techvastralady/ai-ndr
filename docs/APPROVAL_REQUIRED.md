# Approval log

Every action that costs money, touches real people/data, or is irreversible is listed here **before** it happens.
Format per request: action · why · cost? · expected INR · if declined · decision (date).

## Open requests
| # | Action | Why | Costs money? | Expected INR | If declined | Decision |
|---|---|---|---|---|---|---|
| 3 | Install Docker Desktop + WSL2 on the Windows PC | Run Postgres/Redis/compose locally | No (free for personal/small business <250 staff & <$10M revenue) | ₹0 | Use SQLite locally, Postgres only in CI | pending |

## Technical switches tied to approvals
| Setting | Default | Turning it on requires |
|---|---|---|
| `TELEPHONY_LIVE_CALLS_ENABLED` | false | Approval of provider, pricing, compliance and test destination |
| `INTEGRATIONS_MODE=live` | mock | Approval per store/courier account |
| `ALLOW_CUSTOMER_AUDIO_TRAINING` | false | Approval + documented legal basis and customer consent |

## Standing rules (always require approval)
GPU purchase · paid cloud/API · payment details · production deploy · DNS · real calls · customer messages ·
real customer data import · training on customer audio · voice cloning of a real person · deleting important data ·
irreversible infra changes.

## Decision history
| Date | Request | Decision |
|---|---|---|
| 2026-12-22 | Approve Phase 0 plan and start Phase 1 | ✅ Approved by owner in chat |
| 2026-12-22 | Push code to GitHub | ✅ Owner provided https://github.com/techvastralady/ai-ndr (note: repo is currently PUBLIC) |
