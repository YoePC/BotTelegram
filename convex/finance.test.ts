/// <reference types="vite/client" />

import { convexTest } from "convex-test";
import { describe, expect, it } from "vitest";
import { internal } from "./_generated/api";
import schema from "./schema";

const modules = import.meta.glob("./**/*.ts");

describe("Convex cash finance workflows", () => {
  it("credits a verified deposit once and rejects duplicate references", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Transferencia USD", kind: "transferencia", currency: "USD",
      instructions: "Transfiere y conserva el comprobante.", recipient_label: "Cuenta",
      recipient_details_encrypted: "fernet:encrypted-recipient", admin_id: 9001,
    });
    const requestId = await t.mutation(internal.finance.createDepositRequest, {
      user_id: 101, payment_method_id: methodId, currency: "USD",
      amount_minor: 1250, reference: "REF-1001",
    });
    await expect(t.mutation(internal.finance.createDepositRequest, {
      user_id: 102, payment_method_id: methodId, currency: "USD",
      amount_minor: 1250, reference: "REF-1001",
    })).rejects.toThrow(/referencia ya fue utilizada/);

    expect(await t.mutation(internal.finance.reviewDepositRequest, {
      request_id: requestId, status: "verified", admin_id: 9001,
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewDepositRequest, {
      request_id: requestId, status: "verified", admin_id: 9001,
    })).toBe(false);

    expect(await t.query(internal.finance.getCashBalance, { user_id: 101, currency: "USD" }))
      .toEqual({ balance_minor: 1250, reserved_minor: 0, available_minor: 1250 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger).toHaveLength(1);
    expect(ledger[0]).toMatchObject({ kind: "deposit_credit", amount_minor: 1250, idempotency_key: `deposit:${requestId}` });
  });

  it("reserves a payout, requires approval, and only debits after paid confirmation", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 202, kind: "zelle", currency: "USD", holder_name: "Titular Prueba",
      encrypted_details: "fernet:encrypted-zelle", masked_details: "***@example.com",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 202, currency: "USD", balance_minor: 10000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const payoutId = await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 202, destination_id: destinationId, amount_minor: 3500,
      encrypted_snapshot: "fernet:encrypted-snapshot",
    });
    expect(await t.query(internal.finance.getCashBalance, { user_id: 202, currency: "USD" }))
      .toEqual({ balance_minor: 10000, reserved_minor: 3500, available_minor: 6500 });

    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: payoutId, admin_id: 9001, action: "paid", payment_reference: "BANK-REF",
    })).toBe(false);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: payoutId, admin_id: 9001, action: "approved",
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: payoutId, admin_id: 9001, action: "paid", payment_reference: "BANK-REF",
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: payoutId, admin_id: 9001, action: "paid", payment_reference: "BANK-REF",
    })).toBe(false);

    expect(await t.query(internal.finance.getCashBalance, { user_id: 202, currency: "USD" }))
      .toEqual({ balance_minor: 6500, reserved_minor: 0, available_minor: 6500 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger.map(x => x.kind).sort()).toEqual(["payout_paid", "payout_reserve"]);
  });

  it("releases reserved funds when an administrator rejects a payout", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 303, kind: "bank_account", currency: "DOP", holder_name: "Titular",
      encrypted_details: "fernet:bank", masked_details: "Banco ····1234",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 303, currency: "DOP", balance_minor: 50000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const id = await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 303, destination_id: destinationId, amount_minor: 12000,
      encrypted_snapshot: "fernet:snapshot",
    });
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: id, admin_id: 9001, action: "rejected", note: "Revisión",
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: id, admin_id: 9001, action: "rejected", note: "Reintento",
    })).toBe(false);
    expect(await t.query(internal.finance.getCashBalance, { user_id: 303, currency: "DOP" }))
      .toEqual({ balance_minor: 50000, reserved_minor: 0, available_minor: 50000 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger.map(x => x.kind).sort()).toEqual(["payout_release", "payout_reserve"]);
    expect(ledger.filter(x => x.idempotency_key === `payout_release:${id}`)).toHaveLength(1);
  });

  it("does not expose encrypted payout snapshots in administrative payout lists", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 505, kind: "bank_account", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:destination", masked_details: "****1234",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 505, currency: "USD", balance_minor: 5000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 505, destination_id: destinationId, amount_minor: 1000,
      encrypted_snapshot: "fernet:secret-snapshot",
    });
    const rows = await t.query(internal.finance.listPayoutRequests, {});
    expect(rows).toHaveLength(1);
    expect(rows[0]).not.toHaveProperty("destination_snapshot");
    expect(rows[0]).toHaveProperty("amount_minor", 1000);
  });

  it("returns encrypted destination details only for the owning user", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 606, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "enc:v1:private-contact", masked_details: "c***@example.com",
    });
    const own = await t.query(internal.finance.getPayoutDestinationForUser, {
      user_id: 606, destination_id: destinationId,
    });
    expect(own).toMatchObject({
      id: destinationId, user_id: 606, encrypted_details: "enc:v1:private-contact",
    });
    expect(await t.query(internal.finance.getPayoutDestinationForUser, {
      user_id: 607, destination_id: destinationId,
    })).toBeNull();
    await t.mutation(internal.finance.deactivatePayoutDestination, {
      user_id: 606, destination_id: destinationId,
    });
    expect(await t.query(internal.finance.getPayoutDestinationForUser, {
      user_id: 606, destination_id: destinationId,
    })).toBeNull();
  });

  it("does not expose encrypted payout destination data in a user's destination list", async () => {
    const t = convexTest(schema, modules);
    await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 404, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:private-contact", masked_details: "***@example.com",
    });
    const rows = await t.query(internal.finance.listUserPayoutDestinations, { user_id: 404 });
    expect(rows).toHaveLength(1);
    expect(rows[0]).not.toHaveProperty("details");
    expect(rows[0]).toHaveProperty("masked_details", "***@example.com");
    expect(await t.query(internal.finance.listUserPayoutDestinations, { user_id: 405 })).toHaveLength(0);
  });

  it("filters financial history by owner, kind, status and currency without exposing payout snapshots", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Método USD", kind: "transferencia", currency: "USD", instructions: "Instrucciones",
      recipient_label: "Cuenta", recipient_details_encrypted: "enc:v1:recipient", admin_id: 9001,
    });
    const depositId = await t.mutation(internal.finance.createDepositRequest, {
      user_id: 808, payment_method_id: methodId, currency: "USD", amount_minor: 3000, reference: "REF-HISTORY",
    });
    await t.mutation(internal.finance.reviewDepositRequest, {
      request_id: depositId, status: "verified", admin_id: 9001,
    });
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 808, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "enc:v1:destination", masked_details: "c***@example.com",
    });
    const payoutId = await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 808, destination_id: destinationId, amount_minor: 1000, encrypted_snapshot: "enc:v1:snapshot",
    });
    const history = await t.query(internal.finance.listFinancialHistory, {
      user_id: 808, kind: "all", status: "all", currency: "USD", limit: 8, offset: 0,
    });
    expect(history).toHaveLength(2);
    expect(history.map(x => x.kind).sort()).toEqual(["deposit", "payout"]);
    expect(history.every(x => !("destination_snapshot" in x))).toBe(true);
    expect(await t.query(internal.finance.getFinancialHistoryItem, {
      user_id: 809, kind: "payout", request_id: payoutId,
    })).toBeNull();
    expect(await t.query(internal.finance.getFinancialHistoryItem, {
      user_id: 808, kind: "deposit", request_id: depositId,
    })).toMatchObject({ id: depositId, kind: "deposit", status: "verified" });
    expect(await t.query(internal.finance.searchFinancialHistory, { query: "D" + depositId }))
      .toMatchObject([{ id: depositId, kind: "deposit" }]);
    expect(await t.query(internal.finance.searchFinancialHistory, { query: "808" }))
      .toHaveLength(2);
  });

  it("normalizes deposit currency like SQLite", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Transferencia USD", kind: "transferencia", currency: "USD",
      instructions: "Instrucciones", recipient_label: "Cuenta",
      recipient_details_encrypted: "fernet:recipient", admin_id: 9001,
    });
    const requestId = await t.mutation(internal.finance.createDepositRequest, {
      user_id: 909, payment_method_id: methodId, currency: "usd",
      amount_minor: 1000, reference: "REF-CASE",
    });
    const row = await t.run(ctx => ctx.db.query("deposit_requests")
      .withIndex("by_legacy_id", q => q.eq("id", requestId)).unique());
    expect(row?.currency).toBe("USD");
  });

  it("rejects duplicate deposit references regardless of currency letter case", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Transferencia USD", kind: "transferencia", currency: "USD",
      instructions: "Instrucciones", recipient_label: "Cuenta",
      recipient_details_encrypted: "fernet:recipient", admin_id: 9001,
    });
    await t.mutation(internal.finance.createDepositRequest, {
      user_id: 913, payment_method_id: methodId, currency: "USD",
      amount_minor: 1500, reference: "REF-CASE-DUP",
    });
    await expect(t.mutation(internal.finance.createDepositRequest, {
      user_id: 914, payment_method_id: methodId, currency: "usd",
      amount_minor: 1500, reference: "REF-CASE-DUP",
    })).rejects.toThrow("Esa referencia ya fue utilizada para este método.");
    const rows = await t.run(ctx => ctx.db.query("deposit_requests").collect());
    expect(rows).toHaveLength(1);
  });

  it("credits a verified deposit once while preserving reserved cash", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Transferencia DOP", kind: "transferencia", currency: "DOP",
      instructions: "Instrucciones", recipient_label: "Cuenta",
      recipient_details_encrypted: "fernet:recipient", admin_id: 9001,
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 915, currency: "DOP", balance_minor: 10000,
        reserved_minor: 3000, updated_at: new Date().toISOString(),
      });
    });
    const requestId = await t.mutation(internal.finance.createDepositRequest, {
      user_id: 915, payment_method_id: methodId, currency: "DOP",
      amount_minor: 2500, reference: "REF-PRESERVE-RESERVE",
    });
    expect(await t.mutation(internal.finance.reviewDepositRequest, {
      request_id: requestId, status: "verified", admin_id: 9001,
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewDepositRequest, {
      request_id: requestId, status: "verified", admin_id: 9001,
    })).toBe(false);
    expect(await t.query(internal.finance.getCashBalance, { user_id: 915, currency: "DOP" }))
      .toEqual({ balance_minor: 12500, reserved_minor: 3000, available_minor: 9500 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger.filter(x => x.idempotency_key === `deposit:${requestId}`)).toHaveLength(1);
    expect(ledger[0]).toMatchObject({
      user_id: 915, currency: "DOP", amount_minor: 2500,
      kind: "deposit_credit", reference_type: "deposit", reference_id: requestId,
    });
  });

  it("does not credit a deposit when the resulting cash balance exceeds safe integer precision", async () => {
    const t = convexTest(schema, modules);
    const methodId = await t.mutation(internal.finance.createPaymentMethod, {
      name: "Transferencia USD", kind: "transferencia", currency: "USD",
      instructions: "Instrucciones", recipient_label: "Cuenta",
      recipient_details_encrypted: "fernet:recipient", admin_id: 9001,
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 916, currency: "USD", balance_minor: Number.MAX_SAFE_INTEGER - 500,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const requestId = await t.mutation(internal.finance.createDepositRequest, {
      user_id: 916, payment_method_id: methodId, currency: "USD",
      amount_minor: 1000, reference: "REF-OVERFLOW",
    });
    await expect(t.mutation(internal.finance.reviewDepositRequest, {
      request_id: requestId, status: "verified", admin_id: 9001,
    })).rejects.toThrow("Saldo monetario inconsistente.");
    const request = await t.run(ctx => ctx.db.query("deposit_requests")
      .withIndex("by_legacy_id", q => q.eq("id", requestId)).unique());
    expect(request?.status).toBe("pending_review");
    const account = await t.query(internal.finance.getCashBalance, { user_id: 916, currency: "USD" });
    expect(account.balance_minor).toBe(Number.MAX_SAFE_INTEGER - 500);
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger).toHaveLength(0);
  });

  it("truncates long payout payment references to 200 characters like SQLite", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 910, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:contact", masked_details: "***@example.com",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 910, currency: "USD", balance_minor: 5000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const requestId = await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 910, destination_id: destinationId, amount_minor: 1000,
      encrypted_snapshot: "fernet:snapshot",
    });
    await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: requestId, admin_id: 9001, action: "approved",
    });
    const longReference = "R".repeat(240);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: requestId, admin_id: 9001, action: "paid",
      payment_reference: longReference,
    })).toBe(true);
    const row = await t.run(ctx => ctx.db.query("payout_requests")
      .withIndex("by_legacy_id", q => q.eq("id", requestId)).unique());
    expect(row?.payment_reference).toBe("R".repeat(200));
  });

  it("rejects unsafe or inconsistent cash account values", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 919, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:zelle", masked_details: "u***@example.com",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 919, currency: "USD", balance_minor: Number.MAX_SAFE_INTEGER + 1,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    await expect(t.query(internal.finance.getCashBalance, { user_id: 919, currency: "USD" }))
      .rejects.toThrow(/Saldo monetario inconsistente/);
    await expect(t.mutation(internal.finance.createPayoutRequest, {
      user_id: 919, destination_id: destinationId, amount_minor: 100,
      encrypted_snapshot: "fernet:snapshot",
    })).rejects.toThrow(/Saldo monetario inconsistente/);
  });

  it("prevents concurrent payouts from reserving more than the available balance", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 911, kind: "bank_account", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:bank", masked_details: "****4321",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 911, currency: "USD", balance_minor: 10000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const attempts = await Promise.allSettled([
      t.mutation(internal.finance.createPayoutRequest, {
        user_id: 911, destination_id: destinationId, amount_minor: 7000,
        encrypted_snapshot: "fernet:snapshot-one",
      }),
      t.mutation(internal.finance.createPayoutRequest, {
        user_id: 911, destination_id: destinationId, amount_minor: 7000,
        encrypted_snapshot: "fernet:snapshot-two",
      }),
    ]);
    expect(attempts.filter(x => x.status === "fulfilled")).toHaveLength(1);
    expect(attempts.filter(x => x.status === "rejected")).toHaveLength(1);
    expect(await t.query(internal.finance.getCashBalance, { user_id: 911, currency: "USD" }))
      .toEqual({ balance_minor: 10000, reserved_minor: 7000, available_minor: 3000 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger.filter(x => x.kind === "payout_reserve")).toHaveLength(1);
  });

  it("does not release a payout reservation if the payout was already paid", async () => {
    const t = convexTest(schema, modules);
    const destinationId = await t.mutation(internal.finance.createPayoutDestination, {
      user_id: 912, kind: "zelle", currency: "USD", holder_name: "Titular",
      encrypted_details: "fernet:zelle", masked_details: "u***@example.com",
    });
    await t.run(async ctx => {
      await ctx.db.insert("cash_accounts", {
        id: 1, user_id: 912, currency: "USD", balance_minor: 8000,
        reserved_minor: 0, updated_at: new Date().toISOString(),
      });
    });
    const id = await t.mutation(internal.finance.createPayoutRequest, {
      user_id: 912, destination_id: destinationId, amount_minor: 2500,
      encrypted_snapshot: "fernet:snapshot",
    });
    await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: id, admin_id: 9001, action: "approved",
    });
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: id, admin_id: 9001, action: "paid", payment_reference: "BANK-912",
    })).toBe(true);
    expect(await t.mutation(internal.finance.reviewPayoutRequest, {
      request_id: id, admin_id: 9001, action: "rejected",
    })).toBe(false);
    expect(await t.query(internal.finance.getCashBalance, { user_id: 912, currency: "USD" }))
      .toEqual({ balance_minor: 5500, reserved_minor: 0, available_minor: 5500 });
    const ledger = await t.run(ctx => ctx.db.query("cash_ledger").collect());
    expect(ledger.map(x => x.kind).sort()).toEqual(["payout_paid", "payout_reserve"]);
  });

});
