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


async function buildRobotLeaderboard(ctx: any, competitionId?: number, limit = 10) {
  const robots = competitionId === undefined
    ? await ctx.db.query("robots").collect()
    : await (async () => {
        const registrations = await ctx.db.query("competition_robots")
          .withIndex("by_competition", (q: any) => q.eq("competition_id", competitionId))
          .collect();
        const registered = new Set(registrations.map((row: any) => row.robot_id));
        return (await ctx.db.query("robots").collect()).filter((robot: any) => registered.has(robot.id));
      })();
  const byId = new Map<number, {
    robot_id: number; name: string; owner_telegram_id: number;
    wins: number; losses: number; played: number; win_rate: number;
  }>(robots.map((robot: any) => [robot.id, {
    robot_id: robot.id, name: robot.name, owner_telegram_id: robot.owner_telegram_id,
    wins: 0, losses: 0, played: 0, win_rate: 0,
  }] as const));
  const matches = competitionId === undefined
    ? await ctx.db.query("matches").collect()
    : await ctx.db.query("matches").withIndex("by_competition", (q: any) =>
        q.eq("competition_id", competitionId)).collect();
  for (const match of matches) {
    if (match.status !== "finished" || match.robot_a_id === undefined ||
        match.robot_b_id === undefined || match.winner_robot_id === undefined) continue;
    if (![match.robot_a_id, match.robot_b_id].includes(match.winner_robot_id)) continue;
    const robotA = byId.get(match.robot_a_id);
    const robotB = byId.get(match.robot_b_id);
    if (!robotA || !robotB || robotA.robot_id === robotB.robot_id) continue;
    const winner = byId.get(match.winner_robot_id);
    const loser = byId.get(match.winner_robot_id === match.robot_a_id ? match.robot_b_id : match.robot_a_id);
    if (!winner || !loser) continue;
    winner.wins++;
    winner.played++;
    loser.losses++;
    loser.played++;
  }
  const rows = [...byId.values()].map((row: any) => ({
    ...row, win_rate: row.played ? Math.round(row.wins / row.played * 10000) / 100 : 0,
  }));
  rows.sort((a: any, b: any) =>
    b.wins - a.wins || b.win_rate - a.win_rate ||
    b.played - a.played || a.losses - b.losses || a.robot_id - b.robot_id);
  return rows.slice(0, limit).map((row: any, index: number) => ({ rank: index + 1, ...row }));
}

export const getLeaderboard = internalQuery({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    return await buildRobotLeaderboard(ctx, undefined, limit);
  },
});

export const getCompetitionLeaderboard = internalQuery({
  args: { competition_id: v.number(), limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.competition_id) || args.competition_id <= 0) {
      throw new Error("competition_id no válido.");
    }
    const competition = await ctx.db.query("competitions")
      .withIndex("by_legacy_id", (q) => q.eq("id", args.competition_id)).unique();
    if (!competition) return null;
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    return await buildRobotLeaderboard(ctx, args.competition_id, limit);
  },
});
