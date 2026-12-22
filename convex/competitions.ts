import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();

function validDate(value: string): boolean {
  return Number.isFinite(Date.parse(value));
}

export const create = internalMutation({
  args: {
    name: v.string(),
    description: v.string(),
    starts_at: v.string(),
    ends_at: v.string(),
    created_by: v.number(),
  },
  handler: async (ctx, args) => {
    const name = args.name.trim();
    const description = args.description.trim();
    if (!name || name.length > 100) throw new Error("El nombre debe tener entre 1 y 100 caracteres.");
    if (description.length > 2000) throw new Error("La descripción supera 2000 caracteres.");
    if (!validDate(args.starts_at) || !validDate(args.ends_at)) {
      throw new Error("Las fechas deben ser válidas y estar en formato ISO.");
    }
    if (Date.parse(args.ends_at) <= Date.parse(args.starts_at)) {
      throw new Error("La fecha final debe ser posterior a la inicial.");
    }
    if (!Number.isSafeInteger(args.created_by) || args.created_by <= 0) {
      throw new Error("Administrador no válido.");
    }

    const last = await ctx.db.query("competitions").withIndex("by_legacy_id")
      .order("desc").first();
    const id = (last?.id ?? 0) + 1;
    await ctx.db.insert("competitions", {
      id, name, description, starts_at: args.starts_at, ends_at: args.ends_at,
      status: "registration", created_by: args.created_by, created_at: now(),
    });
    const lastAudit = await ctx.db.query("audit_logs").withIndex("by_legacy_id")
      .order("desc").first();
    await ctx.db.insert("audit_logs", {
      id: (lastAudit?.id ?? 0) + 1, admin_id: args.created_by,
      action: "create_competition", target_id: id, details: name, created_at: now(),
    });
    return id;
  },
});

export const list = internalQuery({
  args: { include_finished: v.optional(v.boolean()) },
  handler: async (ctx, args) => {
    const rows = await ctx.db.query("competitions").collect();
    const visible = args.include_finished
      ? rows
      : rows.filter((row) => ["registration", "active"].includes(row.status));
    return visible.sort((a, b) => b.id - a.id).slice(0, 20);
  },
});

export const get = internalQuery({
  args: { competition_id: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.competition_id) || args.competition_id <= 0) {
      throw new Error("competition_id no válido.");
    }
    return await ctx.db.query("competitions")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.competition_id)).unique();
  },
});

export const getStats = internalQuery({
  args: { competition_id: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.competition_id) || args.competition_id <= 0) {
      throw new Error("competition_id no válido.");
    }
    const competition = await ctx.db.query("competitions")
      .withIndex("by_legacy_id", q => q.eq("id", args.competition_id)).unique();
    if (!competition) return null;
    const [matches, results, registrations] = await Promise.all([
      ctx.db.query("matches").withIndex("by_competition", q =>
        q.eq("competition_id", args.competition_id)).collect(),
      ctx.db.query("results").collect(),
      ctx.db.query("competition_robots").withIndex("by_competition", q =>
        q.eq("competition_id", args.competition_id)).collect(),
    ]);
    const matchIds = new Set(matches.map(match => match.id));
    return {
      competition_id: competition.id, name: competition.name, status: competition.status,
      registered_robots: registrations.length, total_matches: matches.length,
      finished_matches: matches.filter(match => match.status === "finished").length,
      live_matches: matches.filter(match => match.status === "live").length,
      scheduled_matches: matches.filter(match => match.status === "scheduled").length,
      results_count: results.filter(result => matchIds.has(result.match_id)).length,
    };
  },
});

export const registerRobot = internalMutation({
  args: { competition_id: v.number(), robot_id: v.number(), telegram_id: v.number() },
  handler: async (ctx, args) => {
    const competition = await ctx.db.query("competitions")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.competition_id)).unique();
    if (!competition || competition.status !== "registration") {
      throw new Error("La competencia no existe o ya no admite inscripciones.");
    }
    if (Date.parse(competition.starts_at) <= Date.now()) {
      throw new Error("La competencia ya comenzó; no admite inscripciones.");
    }
    const robot = await ctx.db.query("robots")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.robot_id)).unique();
    if (!robot || robot.owner_telegram_id !== args.telegram_id) {
      throw new Error("El robot no existe o no pertenece a este usuario.");
    }
    const existing = await ctx.db.query("competition_robots")
      .withIndex("by_competition_robot", (q) =>
        q.eq("competition_id", args.competition_id).eq("robot_id", args.robot_id))
      .unique();
    if (existing) return { registered: false, reason: "already_registered" };
    await ctx.db.insert("competition_robots", {
      competition_id: args.competition_id, robot_id: args.robot_id, registered_at: now(),
    });
    return { registered: true };
  },
});

export const setStatus = internalMutation({
  args: { competition_id: v.number(), status: v.string(), admin_id: v.number() },
  handler: async (ctx, args) => {
    const allowed = ["registration", "active", "finished", "cancelled"];
    if (!allowed.includes(args.status)) throw new Error("Estado de competencia no válido.");
    if (!Number.isSafeInteger(args.admin_id) || args.admin_id <= 0) {
      throw new Error("Administrador no válido.");
    }
    const competition = await ctx.db.query("competitions")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.competition_id)).unique();
    if (!competition) return false;
    await ctx.db.patch(competition._id, { status: args.status });
    const lastAudit = await ctx.db.query("audit_logs").withIndex("by_legacy_id")
      .order("desc").first();
    await ctx.db.insert("audit_logs", {
      id: (lastAudit?.id ?? 0) + 1, admin_id: args.admin_id,
      action: "update_competition_status", target_id: args.competition_id,
      details: args.status, created_at: now(),
    });
    return true;
  },
});

export const listRobots = internalQuery({
  args: { competition_id: v.number() },
  handler: async (ctx, args) => {
    const rows = await ctx.db.query("competition_robots")
      .withIndex("by_competition", (q) => q.eq("competition_id", args.competition_id))
      .collect();
    const output = [];
    for (const row of rows) {
      const robot = await ctx.db.query("robots")
        .withIndex("by_legacy_id", (q) => q.eq("id", row.robot_id)).unique();
      if (!robot) continue;
      const owner = await ctx.db.query("users")
        .withIndex("by_telegram_id", (q) => q.eq("telegram_id", robot.owner_telegram_id)).unique();
      output.push({
        id: robot.id, name: robot.name, description: robot.description,
        first_name: owner?.first_name, display_name: owner?.display_name,
        username: owner?.username,
      });
    }
    return output.sort((a, b) => a.id - b.id);
  },
});
