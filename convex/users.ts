import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();

export const register = internalMutation({
  args: {
    telegram_id: v.number(),
    username: v.optional(v.string()),
    first_name: v.string(),
  },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.telegram_id) || args.telegram_id <= 0) {
      throw new Error("telegram_id debe ser un entero positivo.");
    }
    if (args.first_name.length > 128 || (args.username?.length ?? 0) > 64) {
      throw new Error("Los datos del perfil exceden la longitud permitida.");
    }

    const user = await ctx.db
      .query("users")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.telegram_id))
      .unique();

    if (user) {
      await ctx.db.patch(user._id, {
        username: args.username,
        first_name: args.first_name,
      });
    } else {
      await ctx.db.insert("users", {
        telegram_id: args.telegram_id,
        username: args.username,
        first_name: args.first_name,
        is_banned: false,
        created_at: now(),
      });
    }

    const wallet = await ctx.db
      .query("wallets")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.telegram_id))
      .unique();

    // La billetera virtual se crea una sola vez y nunca se reinicia al registrar.
    if (!wallet) {
      await ctx.db.insert("wallets", {
        telegram_id: args.telegram_id,
        balance: 1000,
        created_at: now(),
      });
    }

    return { registered: true, telegram_id: args.telegram_id };
  },
});

export const get = internalQuery({
  args: { telegram_id: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.telegram_id) || args.telegram_id <= 0) {
      throw new Error("telegram_id no válido.");
    }
    return await ctx.db
      .query("users")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.telegram_id))
      .unique();
  },
});

export const setDisplayName = internalMutation({
  args: { telegram_id: v.number(), display_name: v.string() },
  handler: async (ctx, args) => {
    const value = args.display_name.trim();
    if (!value || value.length > 40) {
      throw new Error("El nombre público debe tener entre 1 y 40 caracteres.");
    }
    const user = await ctx.db
      .query("users")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.telegram_id))
      .unique();
    if (!user) return false;
    await ctx.db.patch(user._id, { display_name: value });
    return true;
  },
});

export const setBanned = internalMutation({
  args: {
    telegram_id: v.number(),
    banned: v.boolean(),
    admin_id: v.number(),
  },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.admin_id) || args.admin_id <= 0) {
      throw new Error("Administrador no válido.");
    }
    const user = await ctx.db
      .query("users")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.telegram_id))
      .unique();
    if (!user) return false;

    await ctx.db.patch(user._id, { is_banned: args.banned });

    const lastLog = await ctx.db
      .query("audit_logs")
      .withIndex("by_legacy_id")
      .order("desc")
      .first();
    await ctx.db.insert("audit_logs", {
      id: (lastLog?.id ?? 0) + 1,
      admin_id: args.admin_id,
      action: args.banned ? "ban_user" : "unban_user",
      target_id: args.telegram_id,
      details: args.banned ? "Usuario bloqueado" : "Usuario desbloqueado",
      created_at: now(),
    });
    return true;
  },
});


function publicUser(user: any) {
  const { _id, _creationTime, ...fields } = user;
  return fields;
}

export const listAdmin = internalQuery({
  args: {
    limit: v.optional(v.number()),
    offset: v.optional(v.number()),
    banned_only: v.optional(v.boolean()),
  },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(50, Math.floor(args.limit ?? 10)));
    const offset = Math.max(0, Math.floor(args.offset ?? 0));
    let rows = await ctx.db.query("users").collect();
    if (args.banned_only !== undefined) {
      rows = rows.filter((user) => Boolean(user.is_banned) === args.banned_only);
    }
    rows.sort((a, b) =>
      (b.created_at ?? "").localeCompare(a.created_at ?? "") ||
      b.telegram_id - a.telegram_id,
    );
    return rows.slice(offset, offset + limit).map(publicUser);
  },
});

export const searchAdmin = internalQuery({
  args: { term: v.string(), limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const needle = args.term.trim().toLocaleLowerCase();
    if (!needle) return [];
    const limit = Math.max(1, Math.min(25, Math.floor(args.limit ?? 10)));
    const rows = (await ctx.db.query("users").collect()).filter((user) =>
      String(user.telegram_id).includes(needle) ||
      (user.display_name ?? "").toLocaleLowerCase().includes(needle) ||
      (user.first_name ?? "").toLocaleLowerCase().includes(needle) ||
      (user.username ?? "").toLocaleLowerCase().includes(needle),
    );
    rows.sort((a, b) =>
      (b.created_at ?? "").localeCompare(a.created_at ?? "") ||
      b.telegram_id - a.telegram_id,
    );
    return rows.slice(0, limit).map(publicUser);
  },
});

export const countAdmin = internalQuery({
  args: { banned_only: v.optional(v.boolean()) },
  handler: async (ctx, args) => {
    const rows = await ctx.db.query("users").collect();
    return args.banned_only === undefined
      ? rows.length
      : rows.filter((user) => Boolean(user.is_banned) === args.banned_only).length;
  },
});
