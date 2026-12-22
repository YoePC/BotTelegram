import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();

export const create = internalMutation({
  args: {
    name: v.string(),
    description: v.string(),
    owner_telegram_id: v.number(),
  },
  handler: async (ctx, args) => {
    const name = args.name.trim();
    const description = args.description.trim();
    if (!name || name.length > 60) {
      throw new Error("El nombre del robot debe tener entre 1 y 60 caracteres.");
    }
    if (description.length > 500) {
      throw new Error("La descripción no puede superar 500 caracteres.");
    }
    if (!Number.isSafeInteger(args.owner_telegram_id) || args.owner_telegram_id <= 0) {
      throw new Error("Propietario no válido.");
    }

    const owner = await ctx.db
      .query("users")
      .withIndex("by_telegram_id", (q) => q.eq("telegram_id", args.owner_telegram_id))
      .unique();
    if (!owner || owner.is_banned) {
      throw new Error("El propietario no existe o está bloqueado.");
    }

    const duplicate = await ctx.db
      .query("robots")
      .withIndex("by_owner_name", (q) =>
        q.eq("owner_telegram_id", args.owner_telegram_id).eq("name", name),
      )
      .unique();
    if (duplicate) return "duplicate";

    const lastRobot = await ctx.db
      .query("robots")
      .withIndex("by_legacy_id")
      .order("desc")
      .first();
    const id = (lastRobot?.id ?? 0) + 1;

    await ctx.db.insert("robots", {
      id,
      name,
      description,
      owner_telegram_id: args.owner_telegram_id,
      created_at: now(),
    });
    return String(id);
  },
});

export const listByOwner = internalQuery({
  args: { owner_telegram_id: v.number() },
  handler: async (ctx, args) => {
    const rows = await ctx.db
      .query("robots")
      .withIndex("by_owner", (q) => q.eq("owner_telegram_id", args.owner_telegram_id))
      .collect();
    return rows.sort((a, b) => b.id - a.id);
  },
});

export const get = internalQuery({
  args: { robot_id: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.robot_id) || args.robot_id <= 0) {
      throw new Error("robot_id no válido.");
    }
    return await ctx.db
      .query("robots")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.robot_id))
      .unique();
  },
});
