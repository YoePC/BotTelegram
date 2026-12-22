import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();
const currencies = ["USD", "DOP", "CUP"] as const;
const kinds = ["transferencia", "tarjeta", "billetera", "zelle", "otro"] as const;

async function nextId(ctx: any, table: "payment_methods" | "deposit_requests" | "payout_destinations" | "cash_accounts" | "cash_ledger" | "payout_requests" | "audit_logs") {
  const last = await ctx.db.query(table).withIndex("by_legacy_id").order("desc").first();
  return (last?.id ?? 0) + 1;
}
async function audit(ctx: any, adminId: number, action: string, targetId: number, details: string) {
  await ctx.db.insert("audit_logs", { id: await nextId(ctx, "audit_logs"), admin_id: adminId,
    action, target_id: targetId, details, created_at: now() });
}
function validId(value: number) { return Number.isSafeInteger(value) && value > 0; }
function validAmount(value: number) { return Number.isSafeInteger(value) && value > 0; }

export const createPaymentMethod = internalMutation({
  args: { name: v.string(), kind: v.string(), currency: v.string(), instructions: v.string(),
    recipient_label: v.string(), recipient_details_encrypted: v.string(), admin_id: v.number() },
  handler: async (ctx, a) => {
    const name = a.name.trim(), instructions = a.instructions.trim();
    if (!name || name.length > 100 || instructions.length > 2000) throw new Error("Nombre o instrucciones no válidos.");
    if (!(kinds as readonly string[]).includes(a.kind) || !(currencies as readonly string[]).includes(a.currency)) throw new Error("Tipo o moneda no permitidos.");
    if (a.kind === "zelle" && a.currency !== "USD") throw new Error("Zelle solo admite USD.");
    if (!a.recipient_details_encrypted || a.recipient_details_encrypted.length > 10000) throw new Error("Los datos del destinatario deben llegar cifrados.");
    if (!validId(a.admin_id)) throw new Error("Administrador no válido.");
    const id = await nextId(ctx, "payment_methods");
    await ctx.db.insert("payment_methods", { id, name, kind: a.kind, currency: a.currency,
      instructions, recipient_label: a.recipient_label.trim().slice(0, 100),
      recipient_details: a.recipient_details_encrypted, is_active: true,
      created_by: a.admin_id, created_at: now() });
    await audit(ctx, a.admin_id, "create_payment_method", id, name + " [" + a.currency + "]");
    return id;
  },
});

export const listPaymentMethods = internalQuery({
  args: { active_only: v.optional(v.boolean()) },
  handler: async (ctx, a) => {
    let rows = await ctx.db.query("payment_methods").collect();
    if (a.active_only) rows = rows.filter(x => x.is_active);
    return rows.sort((x, y) => y.id - x.id).map(({ recipient_details, ...row }) => row);
  },
});

export const getPaymentMethodForAdmin = internalQuery({
  args: { method_id: v.number() },
  handler: async (ctx, a) => ctx.db.query("payment_methods")
    .withIndex("by_legacy_id", q => q.eq("id", a.method_id)).unique(),
});

export const setPaymentMethodActive = internalMutation({
  args: { method_id: v.number(), active: v.boolean(), admin_id: v.number() },
  handler: async (ctx, a) => {
    const row = await ctx.db.query("payment_methods").withIndex("by_legacy_id", q => q.eq("id", a.method_id)).unique();
    if (!row) return false;
    await ctx.db.patch(row._id, { is_active: a.active });
    await audit(ctx, a.admin_id, "toggle_payment_method", a.method_id, a.active ? "active" : "inactive");
    return true;
  },
});

export const createDepositRequest = internalMutation({
  args: { user_id: v.number(), payment_method_id: v.number(), currency: v.string(),
    amount_minor: v.number(), reference: v.string() },
  handler: async (ctx, a) => {
    const currency = a.currency.toUpperCase();
    const reference = a.reference.trim();
    if (!validId(a.user_id) || !validAmount(a.amount_minor) || !(currencies as readonly string[]).includes(currency) || !reference || reference.length > 160) throw new Error("Moneda, importe o referencia no válidos.");
    const method = await ctx.db.query("payment_methods").withIndex("by_legacy_id", q => q.eq("id", a.payment_method_id)).unique();
    if (!method || !method.is_active || method.currency !== currency) throw new Error("El método no está disponible para esa moneda.");
    const duplicates = await ctx.db.query("deposit_requests").collect();
    if (duplicates.some(x => x.payment_method_id === a.payment_method_id && x.currency === currency && x.reference === reference)) throw new Error("Esa referencia ya fue utilizada para este método.");
    const id = await nextId(ctx, "deposit_requests");
    await ctx.db.insert("deposit_requests", { id, user_id: a.user_id, payment_method_id: a.payment_method_id,
      currency, amount_minor: a.amount_minor, reference, status: "pending_review",
      review_note: "", created_at: now() });
    return id;
  },
});

export const listDepositRequests = internalQuery({
  args: { status: v.optional(v.string()), limit: v.optional(v.number()) },
  handler: async (ctx, a) => {
    const allowed = ["pending_review", "verified", "rejected"];
    if (a.status && !allowed.includes(a.status)) throw new Error("Estado no válido.");
    const limit = Math.max(1, Math.min(100, Math.floor(a.limit ?? 30)));
    const [requests, methods, users] = await Promise.all([
      ctx.db.query("deposit_requests").collect(), ctx.db.query("payment_methods").collect(),
      ctx.db.query("users").collect(),
    ]);
    const methodMap = new Map(methods.map(x => [x.id, x.name]));
    const userMap = new Map(users.map(x => [x.telegram_id, x]));
    return requests.filter(x => !a.status || x.status === a.status).sort((x,y) => y.id-x.id).slice(0,limit)
      .map(x => { const u = userMap.get(x.user_id); return { ...x, method_name: methodMap.get(x.payment_method_id) ?? "Método eliminado",
        username: u?.username, first_name: u?.first_name ?? "", display_name: u?.display_name }; });
  },
});

export const reviewDepositRequest = internalMutation({
  args: { request_id: v.number(), status: v.string(), admin_id: v.number(), note: v.optional(v.string()) },
  handler: async (ctx, a) => {
    if (!["verified", "rejected"].includes(a.status) || !validId(a.admin_id)) throw new Error("Revisión no válida.");
    const req = await ctx.db.query("deposit_requests").withIndex("by_legacy_id", q => q.eq("id", a.request_id)).unique();
    if (!req || req.status !== "pending_review") return false;
    if (a.status === "verified") {
      const key = "deposit:" + req.id;
      const prior = await ctx.db.query("cash_ledger").withIndex("by_idempotency", q => q.eq("idempotency_key", key)).unique();
      if (!prior) {
        const accounts = await ctx.db.query("cash_accounts").withIndex("by_user_currency", q => q.eq("user_id", req.user_id).eq("currency", req.currency)).collect();
        if (accounts.length > 1) throw new Error("Cuentas monetarias duplicadas.");
        if (accounts.length) {
          const account = accounts[0];
          const nextBalance = account.balance_minor + req.amount_minor;
          if (!Number.isSafeInteger(account.balance_minor) || !Number.isSafeInteger(account.reserved_minor) ||
            account.balance_minor < 0 || account.reserved_minor < 0 || account.reserved_minor > account.balance_minor ||
            !Number.isSafeInteger(nextBalance)) throw new Error("Saldo monetario inconsistente.");
          await ctx.db.patch(account._id, { balance_minor: nextBalance, updated_at: now() });
        } else {
          await ctx.db.insert("cash_accounts", { id: await nextId(ctx, "cash_accounts"), user_id: req.user_id,
            currency: req.currency, balance_minor: req.amount_minor, reserved_minor: 0, updated_at: now() });
        }
        await ctx.db.insert("cash_ledger", { id: await nextId(ctx, "cash_ledger"), user_id: req.user_id,
          currency: req.currency, amount_minor: req.amount_minor, kind: "deposit_credit",
          reference_type: "deposit", reference_id: req.id, idempotency_key: key, created_at: now() });
      }
    }
    await ctx.db.patch(req._id, { status: a.status, reviewed_by: a.admin_id,
      review_note: (a.note ?? "").trim().slice(0,1000), reviewed_at: now() });
    await audit(ctx, a.admin_id, "review_deposit_request", req.id, a.status);
    return true;
  },
});

export const createPayoutDestination = internalMutation({
  args: { user_id: v.number(), kind: v.string(), currency: v.string(), holder_name: v.string(),
    encrypted_details: v.string(), masked_details: v.string() },
  handler: async (ctx, a) => {
    const holder = a.holder_name.trim();
    if (!validId(a.user_id) || !["bank_account","zelle"].includes(a.kind) ||
      !(currencies as readonly string[]).includes(a.currency) || holder.length < 2 || holder.length > 100 ||
      !a.encrypted_details || a.encrypted_details.length > 10000 || !a.masked_details || a.masked_details.length > 120) {
      throw new Error("Datos del destino no válidos o no cifrados.");
    }
    if (a.kind === "zelle" && a.currency !== "USD") throw new Error("Zelle solo admite USD.");
    const id = await nextId(ctx, "payout_destinations");
    await ctx.db.insert("payout_destinations", { id, user_id: a.user_id, kind: a.kind,
      currency: a.currency, holder_name: holder, details: a.encrypted_details,
      masked_details: a.masked_details, is_active: true, created_at: now(), updated_at: now() });
    return id;
  },
});

export const listUserPayoutDestinations = internalQuery({
  args: { user_id: v.number() },
  handler: async (ctx, a) => {
    const rows = await ctx.db.query("payout_destinations").withIndex("by_user", q => q.eq("user_id", a.user_id)).collect();
    return rows.filter(x => x.user_id === a.user_id).sort((x,y) => y.id-x.id)
      .map(({ details, ...row }) => row);
  },
});

export const getPayoutDestinationForUser = internalQuery({
  args: { user_id: v.number(), destination_id: v.number() },
  handler: async (ctx, a) => {
    if (!validId(a.user_id) || !validId(a.destination_id)) return null;
    const row = await ctx.db.query("payout_destinations")
      .withIndex("by_legacy_id", q => q.eq("id", a.destination_id)).unique();
    if (!row || row.user_id !== a.user_id || !row.is_active) return null;
    // Solo el servicio privado puede recibir el ciphertext; nunca se incluye
    // en listUserPayoutDestinations ni en respuestas públicas de Telegram.
    return {
      id: row.id, user_id: row.user_id, kind: row.kind, currency: row.currency,
      holder_name: row.holder_name, encrypted_details: row.details,
      masked_details: row.masked_details,
    };
  },
});

export const deactivatePayoutDestination = internalMutation({
  args: { user_id: v.number(), destination_id: v.number() },
  handler: async (ctx, a) => {
    const row = await ctx.db.query("payout_destinations").withIndex("by_legacy_id", q => q.eq("id", a.destination_id)).unique();
    if (!row || row.user_id !== a.user_id || !row.is_active) return false;
    const pending = await ctx.db.query("payout_requests").withIndex("by_user", q => q.eq("user_id", a.user_id)).collect();
    if (pending.some(x => x.destination_id === a.destination_id && ["pending_review","approved"].includes(x.status))) return false;
    await ctx.db.patch(row._id, { is_active: false, updated_at: now() });
    return true;
  },
});


export const listFinancialHistory = internalQuery({
  args: { user_id: v.number(), kind: v.optional(v.string()), status: v.optional(v.string()),
    currency: v.optional(v.string()), limit: v.optional(v.number()), offset: v.optional(v.number()) },
  handler: async (ctx, a) => {
    if (!validId(a.user_id)) throw new Error("Usuario no válido.");
    const kind = a.kind ?? "all", status = a.status ?? "all", currency = a.currency ?? "all";
    if (!["all","deposit","payout"].includes(kind)) throw new Error("Tipo no válido.");
    if (!["all","pending_review","verified","rejected","approved","paid","cancelled"].includes(status)) throw new Error("Estado no válido.");
    if (!["all","USD","DOP","CUP"].includes(currency)) throw new Error("Moneda no válida.");
    const [deposits, payouts] = await Promise.all([
      kind === "payout" ? Promise.resolve([]) : ctx.db.query("deposit_requests").withIndex("by_user", q => q.eq("user_id", a.user_id)).collect(),
      kind === "deposit" ? Promise.resolve([]) : ctx.db.query("payout_requests").withIndex("by_user", q => q.eq("user_id", a.user_id)).collect(),
    ]);
    const items = [
      ...deposits.filter((x: any) => x.user_id === a.user_id).map((x: any) => ({ ...x, kind: "deposit", event_at: x.created_at ?? "" })),
      ...payouts.filter((x: any) => x.user_id === a.user_id).map((x: any) => ({ ...x, kind: "payout", event_at: x.requested_at ?? "" })),
    ].filter((x: any) => (status === "all" || x.status === status) && (currency === "all" || x.currency === currency))
      .sort((x: any,y: any) => String(y.event_at).localeCompare(String(x.event_at)) || y.id-x.id);
    const offset = Math.max(0, Math.floor(a.offset ?? 0));
    const limit = Math.max(1, Math.min(20, Math.floor(a.limit ?? 8)));
    return items.slice(offset, offset + limit + 1).map(({ destination_snapshot, ...row }: any) => row);
  },
});

export const getFinancialHistoryItem = internalQuery({
  args: { user_id: v.number(), kind: v.string(), request_id: v.number() },
  handler: async (ctx, a) => {
    if (!validId(a.user_id) || !validId(a.request_id) || !["deposit","payout"].includes(a.kind)) return null;
    const table = a.kind === "deposit" ? "deposit_requests" : "payout_requests";
    const row = await ctx.db.query(table).withIndex("by_legacy_id", q => q.eq("id", a.request_id)).unique();
    if (!row || row.user_id !== a.user_id) return null;
    const { destination_snapshot, ...safeRow } = row as any;
    return { ...safeRow, kind: a.kind };
  },
});

export const searchFinancialHistory = internalQuery({
  args: { query: v.string(), limit: v.optional(v.number()) },
  handler: async (ctx, a) => {
    const value = a.query.trim();
    if (!value || value.length > 32) return [];
    const limit = Math.max(1, Math.min(20, Math.floor(a.limit ?? 10)));
    if (/^[DR][0-9]+$/i.test(value)) {
      const kind = value[0].toUpperCase() === "D" ? "deposit" : "payout";
      const requestId = Number(value.slice(1));
      if (!validId(requestId)) return [];
      const table = kind === "deposit" ? "deposit_requests" : "payout_requests";
      const row = await ctx.db.query(table).withIndex("by_legacy_id", q => q.eq("id", requestId)).unique();
      if (!row) return [];
      const { destination_snapshot, ...safeRow } = row as any;
      return [{ ...safeRow, kind }];
    }
    if (!/^[0-9]+$/.test(value)) return [];
    const userId = Number(value);
    if (!validId(userId)) return [];
    const [deposits, payouts] = await Promise.all([
      ctx.db.query("deposit_requests").withIndex("by_user", q => q.eq("user_id", userId)).collect(),
      ctx.db.query("payout_requests").withIndex("by_user", q => q.eq("user_id", userId)).collect(),
    ]);
    return [
      ...deposits.map((x: any) => ({ ...x, kind: "deposit", event_at: x.created_at ?? "" })),
      ...payouts.map((x: any) => ({ ...x, kind: "payout", event_at: x.requested_at ?? "" })),
    ].sort((x: any,y: any) => String(y.event_at).localeCompare(String(x.event_at)) || y.id-x.id)
      .slice(0, limit).map(({ destination_snapshot, ...row }: any) => row);
  },
});

export const getCashBalance = internalQuery({
  args: { user_id: v.number(), currency: v.string() },
  handler: async (ctx, a) => {
    if (!(currencies as readonly string[]).includes(a.currency)) throw new Error("Moneda no válida.");
    const rows = await ctx.db.query("cash_accounts").withIndex("by_user_currency", q => q.eq("user_id", a.user_id).eq("currency", a.currency)).collect();
    if (rows.length > 1) throw new Error("Cuentas monetarias duplicadas.");
    const row = rows[0];
    const balance = row?.balance_minor ?? 0, reserved = row?.reserved_minor ?? 0;
    if (!Number.isSafeInteger(balance) || !Number.isSafeInteger(reserved) ||
      balance < 0 || reserved < 0 || reserved > balance) throw new Error("Saldo monetario inconsistente.");
    return { balance_minor: balance, reserved_minor: reserved, available_minor: balance - reserved };
  },
});

export const createPayoutRequest = internalMutation({
  args: { user_id: v.number(), destination_id: v.number(), amount_minor: v.number(), encrypted_snapshot: v.string() },
  handler: async (ctx, a) => {
    if (!validId(a.user_id) || !validAmount(a.amount_minor) || !a.encrypted_snapshot || a.encrypted_snapshot.length > 12000) throw new Error("Importe o comprobante cifrado no válido.");
    const dest = await ctx.db.query("payout_destinations").withIndex("by_legacy_id", q => q.eq("id", a.destination_id)).unique();
    if (!dest || dest.user_id !== a.user_id || !dest.is_active) throw new Error("Destino no disponible.");
    const accounts = await ctx.db.query("cash_accounts").withIndex("by_user_currency", q => q.eq("user_id", a.user_id).eq("currency", dest.currency)).collect();
    if (accounts.length !== 1) throw new Error("No existe una cuenta monetaria única.");
    const account = accounts[0];
    const nextReserved = account.reserved_minor + a.amount_minor;
    if (!Number.isSafeInteger(account.balance_minor) || !Number.isSafeInteger(account.reserved_minor) ||
      account.balance_minor < 0 || account.reserved_minor < 0 || account.reserved_minor > account.balance_minor ||
      !Number.isSafeInteger(nextReserved)) throw new Error("Saldo monetario inconsistente.");
    if (account.balance_minor - account.reserved_minor < a.amount_minor) throw new Error("Saldo disponible insuficiente.");
    const id = await nextId(ctx, "payout_requests");
    await ctx.db.insert("payout_requests", { id, user_id: a.user_id, destination_id: a.destination_id,
      currency: dest.currency, amount_minor: a.amount_minor, destination_snapshot: a.encrypted_snapshot,
      status: "pending_review", requested_at: now(), review_note: "", payment_reference: "" });
    await ctx.db.patch(account._id, { reserved_minor: account.reserved_minor + a.amount_minor, updated_at: now() });
    await ctx.db.insert("cash_ledger", { id: await nextId(ctx, "cash_ledger"), user_id: a.user_id,
      currency: dest.currency, amount_minor: -a.amount_minor, kind: "payout_reserve",
      reference_type: "payout", reference_id: id, idempotency_key: "payout_reserve:" + id, created_at: now() });
    return id;
  },
});

export const listPayoutRequests = internalQuery({
  args: { status: v.optional(v.string()), limit: v.optional(v.number()) },
  handler: async (ctx, a) => {
    const allowed = ["pending_review","approved","paid","rejected","cancelled"];
    if (a.status && !allowed.includes(a.status)) throw new Error("Estado no válido.");
    const rows = await ctx.db.query("payout_requests").collect();
    return rows.filter(x => !a.status || x.status === a.status).sort((x,y) => y.id-x.id)
      .slice(0, Math.max(1, Math.min(100, Math.floor(a.limit ?? 50))))
      .map(({ destination_snapshot, ...row }) => row);
  },
});

export const getPayoutRequestForAdmin = internalQuery({
  args: { request_id: v.number() },
  handler: async (ctx, a) => ctx.db.query("payout_requests")
    .withIndex("by_legacy_id", q => q.eq("id", a.request_id)).unique(),
});


export const auditPayoutRequestAccess = internalMutation({
  args: { request_id: v.number(), admin_id: v.number() },
  handler: async (ctx, a) => {
    const row = await ctx.db.query("payout_requests").withIndex("by_legacy_id", q => q.eq("id", a.request_id)).unique();
    if (!row) return false;
    await audit(ctx, a.admin_id, "view_payout_request_destination", row.id,
      "Consulta del destino asociado a una solicitud de retiro");
    return true;
  },
});

export const reviewPayoutRequest = internalMutation({
  args: { request_id: v.number(), admin_id: v.number(), action: v.string(),
    note: v.optional(v.string()), payment_reference: v.optional(v.string()) },
  handler: async (ctx, a) => {
    if (!validId(a.admin_id) || !["approved","rejected","paid"].includes(a.action)) throw new Error("Acción no válida.");
    const req = await ctx.db.query("payout_requests").withIndex("by_legacy_id", q => q.eq("id", a.request_id)).unique();
    if (!req) return false;
    const accounts = await ctx.db.query("cash_accounts").withIndex("by_user_currency", q => q.eq("user_id", req.user_id).eq("currency", req.currency)).collect();
    if (accounts.length !== 1) return false;
    const account = accounts[0], amount = req.amount_minor;
    if (!validAmount(amount) || !Number.isSafeInteger(account.balance_minor) ||
      !Number.isSafeInteger(account.reserved_minor) || account.balance_minor < 0 ||
      account.reserved_minor < amount || account.reserved_minor > account.balance_minor) return false;
    if (a.action === "approved") {
      if (req.status !== "pending_review") return false;
      await ctx.db.patch(req._id, { status: "approved", reviewed_by: a.admin_id, reviewed_at: now(), review_note: (a.note ?? "").trim().slice(0,1000) });
    } else if (a.action === "rejected") {
      if (!["pending_review","approved"].includes(req.status)) return false;
      await ctx.db.patch(account._id, { reserved_minor: account.reserved_minor - amount, updated_at: now() });
      await ctx.db.patch(req._id, { status: "rejected", reviewed_by: a.admin_id, reviewed_at: now(), review_note: (a.note ?? "").trim().slice(0,1000) });
      await ctx.db.insert("cash_ledger", { id: await nextId(ctx, "cash_ledger"), user_id: req.user_id,
        currency: req.currency, amount_minor: amount, kind: "payout_release", reference_type: "payout",
        reference_id: req.id, idempotency_key: "payout_release:" + req.id, created_at: now() });
    } else {
      const reference = (a.payment_reference ?? "").trim().slice(0, 200);
      if (req.status !== "approved" || !reference || account.balance_minor < amount) return false;
      await ctx.db.patch(account._id, { balance_minor: account.balance_minor - amount,
        reserved_minor: account.reserved_minor - amount, updated_at: now() });
      await ctx.db.patch(req._id, { status: "paid", paid_by: a.admin_id, paid_at: now(), payment_reference: reference });
      await ctx.db.insert("cash_ledger", { id: await nextId(ctx, "cash_ledger"), user_id: req.user_id,
        currency: req.currency, amount_minor: -amount, kind: "payout_paid", reference_type: "payout",
        reference_id: req.id, idempotency_key: "payout_paid:" + req.id, created_at: now() });
    }
    await audit(ctx, a.admin_id, "review_payout_request", req.id, a.action);
    return true;
  },
});


/** Destinos para administración: ciphertext solo para el servicio privado. */
export const listPayoutDestinationsForAdmin = internalQuery({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 50)));
    const [destinations, users] = await Promise.all([
      ctx.db.query("payout_destinations").collect(), ctx.db.query("users").collect(),
    ]);
    const byUser = new Map(users.map(user => [user.telegram_id, user]));
    return destinations.sort((a, b) => b.id - a.id).slice(0, limit).map(row => {
      const owner = byUser.get(row.user_id);
      return {
        id: row.id, user_id: row.user_id, kind: row.kind, currency: row.currency,
        holder_name: row.holder_name, encrypted_details: row.details,
        masked_details: row.masked_details, is_active: row.is_active,
        created_at: row.created_at, updated_at: row.updated_at,
        username: owner?.username, first_name: owner?.first_name ?? "",
        display_name: owner?.display_name,
      };
    });
  },
});

export const getPayoutDestinationForAdmin = internalQuery({
  args: { destination_id: v.number() },
  handler: async (ctx, args) => {
    if (!validId(args.destination_id)) return null;
    const row = await ctx.db.query("payout_destinations")
      .withIndex("by_legacy_id", q => q.eq("id", args.destination_id)).unique();
    if (!row || !row.is_active) return null;
    const owner = await ctx.db.query("users")
      .withIndex("by_telegram_id", q => q.eq("telegram_id", row.user_id)).unique();
    return {
      id: row.id, user_id: row.user_id, kind: row.kind, currency: row.currency,
      holder_name: row.holder_name, encrypted_details: row.details,
      masked_details: row.masked_details, is_active: row.is_active,
      created_at: row.created_at, updated_at: row.updated_at,
      username: owner?.username, first_name: owner?.first_name ?? "",
      display_name: owner?.display_name,
    };
  },
});

export const auditPayoutDestinationAccess = internalMutation({
  args: { destination_id: v.number(), admin_id: v.number() },
  handler: async (ctx, args) => {
    if (!validId(args.destination_id) || !validId(args.admin_id)) return false;
    const row = await ctx.db.query("payout_destinations")
      .withIndex("by_legacy_id", q => q.eq("id", args.destination_id)).unique();
    if (!row) return false;
    await audit(ctx, args.admin_id, "view_payout_destination", row.id,
      "Consulta administrativa de destino de cobro");
    return true;
  },
});
