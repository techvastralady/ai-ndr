"""String enums stored as plain strings (portable across SQLite/Postgres, easy to extend)."""

from enum import StrEnum


class NdrReason(StrEnum):
    CUSTOMER_UNAVAILABLE = "customer_unavailable"
    REFUSED = "refused"
    ADDRESS_ISSUE = "address_issue"
    COD_NOT_READY = "cod_not_ready"
    CUSTOMER_RESCHEDULED = "customer_rescheduled"
    PREMISES_CLOSED = "premises_closed"
    OTHER = "other"


class NdrStatus(StrEnum):
    NEW = "new"  # received, not in any campaign
    QUEUED = "queued"  # has a call task waiting
    IN_PROGRESS = "in_progress"  # call happening
    ACTION_PENDING = "action_pending"  # customer answered; action sent to courier/OMS, not yet confirmed
    RESOLVED = "resolved"  # courier/OMS confirmed, or definitive outcome recorded
    UNREACHABLE = "unreachable"  # retries exhausted
    ESCALATED = "escalated"  # needs a human
    CANCELLED = "cancelled"  # opted out / removed


class ActionType(StrEnum):
    REATTEMPT = "reattempt"  # deliver again on next run
    RESCHEDULE = "reschedule"  # deliver on a specific date
    UPDATE_ADDRESS = "update_address"
    UPDATE_PHONE = "update_phone"
    CANCEL = "cancel"  # customer cancels the order
    RTO = "rto"  # return to origin


class ActionStatus(StrEnum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"  # ONLY set from an adapter's confirmed response
    REJECTED = "rejected"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class TaskStatus(StrEnum):
    PENDING = "pending"  # waiting for next_attempt_at / calling window
    IN_PROGRESS = "in_progress"  # claimed by a worker
    COMPLETED = "completed"  # customer reached, outcome recorded
    EXHAUSTED = "exhausted"  # max attempts reached without reaching customer
    CANCELLED = "cancelled"  # opt-out, campaign archived, NDR resolved elsewhere
    SKIPPED = "skipped"  # not callable (invalid/opted-out number)


class CallStatus(StrEnum):
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"  # network/provider error
    INVALID_NUMBER = "invalid_number"


class Intent(StrEnum):
    CUSTOMER_UNAVAILABLE = "CUSTOMER_UNAVAILABLE"
    RESCHEDULE_DELIVERY = "RESCHEDULE_DELIVERY"
    DELIVERY_REFUSED = "DELIVERY_REFUSED"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    ALREADY_DELIVERED = "ALREADY_DELIVERED"
    REQUEST_CALLBACK = "REQUEST_CALLBACK"
    CUSTOMER_CONFIRMED_DELIVERY = "CUSTOMER_CONFIRMED_DELIVERY"
    CUSTOMER_CANCEL_REQUEST = "CUSTOMER_CANCEL_REQUEST"
    UNKNOWN_INTENT = "UNKNOWN_INTENT"
    HUMAN_AGENT_REQUIRED = "HUMAN_AGENT_REQUIRED"
