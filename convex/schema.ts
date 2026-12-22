import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";

// Draft schema for the staged migration from SQLite/Appwrite.
// Legacy numeric IDs are intentionally retained as regular fields during migration.
// Convex's native _id is introduced as the physical document identity.

export default defineSchema({
  users: defineTable({
    telegram_id: v.number(), username: v.optional(v.string()),
    first_name: v.string(), display_name: v.optional(v.string()),
    is_banned: v.optional(v.boolean()), created_at: v.optional(v.string()),
  }).index("by_telegram_id", ["telegram_id"]),

  matches: defineTable({
    id: v.number(), title: v.string(), game: v.string(), scheduled_at: v.string(),
    status: v.string(), created_by: v.number(), created_at: v.optional(v.string()),
    competition_id: v.optional(v.number()), robot_a_id: v.optional(v.number()),
    robot_b_id: v.optional(v.number()), winner_robot_id: v.optional(v.number()),
  }).index("by_legacy_id", ["id"])
    .index("by_status_scheduled", ["status", "scheduled_at"])
    .index("by_competition", ["competition_id"]),

  streams: defineTable({
    id: v.number(), match_id: v.number(), platform: v.string(), url: v.string(),
    created_by: v.number(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_match", ["match_id"]),

  results: defineTable({
    id: v.number(), match_id: v.number(), winner: v.string(), details: v.string(),
    published_by: v.number(), created_at: v.optional(v.string()), winner_robot_id: v.optional(v.number()),
  }).index("by_legacy_id", ["id"]).index("by_match", ["match_id"]),

  audit_logs: defineTable({
    id: v.number(), admin_id: v.number(), action: v.string(),
    target_id: v.optional(v.number()), details: v.string(),
    created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_admin", ["admin_id"])
    .index("by_action_target", ["action", "target_id"]),

  competitions: defineTable({
    id: v.number(), name: v.string(), description: v.string(),
    starts_at: v.string(), ends_at: v.string(), status: v.string(),
    created_by: v.number(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_status", ["status"]),

  robots: defineTable({
    id: v.number(), name: v.string(), description: v.string(),
    owner_telegram_id: v.number(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_owner", ["owner_telegram_id"])
    .index("by_owner_name", ["owner_telegram_id", "name"]),

  competition_robots: defineTable({
    competition_id: v.number(), robot_id: v.number(),
    registered_at: v.optional(v.string()),
  }).index("by_competition", ["competition_id"])
    .index("by_robot", ["robot_id"])
    .index("by_competition_robot", ["competition_id", "robot_id"]),

  wallets: defineTable({
    telegram_id: v.number(), balance: v.number(),
    depleted_at: v.optional(v.string()), created_at: v.optional(v.string()),
  }).index("by_telegram_id", ["telegram_id"]),

  bets: defineTable({
    id: v.number(), match_id: v.number(), user_id: v.number(),
    robot_side: v.string(), amount: v.number(), status: v.string(),
    opponent_bet_id: v.optional(v.number()), created_at: v.optional(v.string()),
    settled_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_match", ["match_id"])
    .index("by_user", ["user_id"]).index("by_match_status", ["match_id", "status"]),

  wallet_transactions: defineTable({
    id: v.number(), user_id: v.optional(v.number()), amount: v.number(),
    kind: v.string(), details: v.string(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_user", ["user_id"]),

  bet_commissions: defineTable({
    id: v.number(), match_id: v.number(), bet_id: v.number(),
    amount: v.number(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_match", ["match_id"])
    .index("by_bet", ["bet_id"]),

  payment_methods: defineTable({
    id: v.number(), name: v.string(), kind: v.string(), currency: v.string(),
    instructions: v.string(), recipient_label: v.optional(v.string()),
    recipient_details: v.optional(v.string()), is_active: v.boolean(),
    created_by: v.number(), created_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_active", ["is_active"]),

  deposit_requests: defineTable({
    id: v.number(), user_id: v.number(), payment_method_id: v.number(),
    currency: v.string(), amount_minor: v.number(), reference: v.optional(v.string()),
    proof_file_id: v.optional(v.string()), status: v.string(),
    reviewed_by: v.optional(v.number()), review_note: v.optional(v.string()),
    created_at: v.optional(v.string()), reviewed_at: v.optional(v.string()),
  }).index("by_legacy_id", ["id"]).index("by_user", ["user_id"])
    .index("by_status", ["status"]).index("by_user_status", ["user_id", "status"]),

  payout_destinations: defineTable({
    id: v.number(), user_id: v.number(), kind: v.string(), currency: v.string(),
    holder_name: v.string(), details: v.string(), masked_details: v.optional(v.string()), is_active: v.boolean(),
    created_at: v.string(), updated_at: v.string(),
  }).index("by_legacy_id", ["id"]).index("by_user", ["user_id"])
    .index("by_user_active", ["user_id", "is_active"]),

  cash_accounts: defineTable({
    id: v.number(), user_id: v.number(), currency: v.string(),
    balance_minor: v.number(), reserved_minor: v.number(), updated_at: v.string(),
  }).index("by_legacy_id", ["id"]).index("by_user_currency", ["user_id", "currency"]),

  cash_ledger: defineTable({
    id: v.number(), user_id: v.number(), currency: v.string(),
    amount_minor: v.number(), kind: v.string(), reference_type: v.string(),
    reference_id: v.number(), idempotency_key: v.string(), created_at: v.string(),
  }).index("by_legacy_id", ["id"]).index("by_idempotency", ["idempotency_key"])
    .index("by_user_currency", ["user_id", "currency"])
    .index("by_reference", ["reference_type", "reference_id"]),

  payout_requests: defineTable({
    id: v.number(), user_id: v.number(), destination_id: v.number(),
    currency: v.string(), amount_minor: v.number(), destination_snapshot: v.string(),
    status: v.string(), requested_at: v.string(), reviewed_by: v.optional(v.number()),
    reviewed_at: v.optional(v.string()), review_note: v.string(),
    paid_by: v.optional(v.number()), paid_at: v.optional(v.string()),
    payment_reference: v.string(),
  }).index("by_legacy_id", ["id"]).index("by_user", ["user_id"])
    .index("by_status", ["status"]).index("by_user_status", ["user_id", "status"]),
});
