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
  const [matches, results] = await Promise.all([
    competitionId === undefined
      ? ctx.db.query("matches").collect()
      : ctx.db.query("matches").withIndex("by_competition", (q: any) =>
          q.eq("competition_id", competitionId)).collect(),
    ctx.db.query("results").collect(),
  ]);
  const resultByMatch = new Map(results.map((row: any) => [row.match_id, row]));
  const byName = new Map<string, any[]>();
  for (const row of byId.values()) {
    const key = row.name.trim().toLocaleLowerCase();
    const group = byName.get(key) ?? [];
    group.push(row);
    byName.set(key, group);
  }
  for (const match of matches) {
    if (match.status !== "finished") continue;
    if (match.robot_a_id !== undefined || match.robot_b_id !== undefined) {
      if (match.robot_a_id === undefined || match.robot_b_id === undefined ||
          match.winner_robot_id === undefined ||
          ![match.robot_a_id, match.robot_b_id].includes(match.winner_robot_id)) continue;
      const robotA = byId.get(match.robot_a_id);
      const robotB = byId.get(match.robot_b_id);
      if (!robotA || !robotB || robotA.robot_id === robotB.robot_id) continue;
      const winner = byId.get(match.winner_robot_id);
      const loser = byId.get(match.winner_robot_id === match.robot_a_id ? match.robot_b_id : match.robot_a_id);
      if (!winner || !loser) continue;
      winner.wins++; winner.played++;
      loser.losses++; loser.played++;
      continue;
    }
    const result: any = resultByMatch.get(match.id);
    if (!result) continue;
    const parts = String(match.title).split(/\s+vs\.?\s+/i);
    if (parts.length !== 2) continue;
    const left = parts[0].trim().toLocaleLowerCase();
    const right = parts[1].trim().toLocaleLowerCase();
    const winnerName = String(result.winner ?? "").trim().toLocaleLowerCase();
    if (left === right || ![left, right].includes(winnerName)) continue;
    const leftRows = byName.get(left) ?? [];
    const rightRows = byName.get(right) ?? [];
    for (const row of leftRows) {
      row.played++;
      if (winnerName === left) row.wins++; else row.losses++;
    }
    for (const row of rightRows) {
      row.played++;
      if (winnerName === right) row.wins++; else row.losses++;
    }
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


/** Perfil e historial de un robot, usando IDs explícitos y compatibilidad histórica por título. */
export const getProfile = internalQuery({
  args: { robot_id: v.number() },
  handler: async (ctx, args) => {
    if (!Number.isSafeInteger(args.robot_id) || args.robot_id <= 0) throw new Error("robot_id no válido.");
    const robot = await ctx.db.query("robots")
      .withIndex("by_legacy_id", q => q.eq("id", args.robot_id)).unique();
    if (!robot) return null;
    const owner = await ctx.db.query("users")
      .withIndex("by_telegram_id", q => q.eq("telegram_id", robot.owner_telegram_id)).unique();
    const [matches, results, competitions] = await Promise.all([
      ctx.db.query("matches").collect(), ctx.db.query("results").collect(),
      ctx.db.query("competitions").collect(),
    ]);
    const byResult = new Map(results.map(row => [row.match_id, row]));
    const compNames = new Map(competitions.map(row => [row.id, row.name]));
    const history: any[] = [];
    let wins = 0, losses = 0;
    for (const match of matches) {
      if (match.status !== "finished") continue;
      const result: any = byResult.get(match.id);
      if (!result) continue;
      let participant = false, won = false;
      if (match.robot_a_id !== undefined || match.robot_b_id !== undefined) {
        if (match.robot_a_id !== args.robot_id && match.robot_b_id !== args.robot_id) continue;
        if (result.winner_robot_id === undefined ||
            ![match.robot_a_id, match.robot_b_id].includes(result.winner_robot_id)) continue;
        participant = true;
        won = result.winner_robot_id === args.robot_id;
      } else {
        const parts = match.title.split(/\s+vs\.?\s+/i);
        if (parts.length !== 2) continue;
        const left = parts[0].trim().toLocaleLowerCase();
        const right = parts[1].trim().toLocaleLowerCase();
        const name = robot.name.trim().toLocaleLowerCase();
        const winner = String(result.winner ?? "").trim().toLocaleLowerCase();
        if (![left, right].includes(name) || ![left, right].includes(winner)) continue;
        participant = true; won = winner === name;
      }
      if (!participant) continue;
      if (won) wins++; else losses++;
      history.push({
        match_id: match.id, title: match.title, game: match.game,
        scheduled_at: match.scheduled_at, winner: result.winner,
        details: result.details ?? "", competition_name: match.competition_id === undefined ? undefined : compNames.get(match.competition_id),
        won,
      });
    }
    history.sort((a, b) => String(b.scheduled_at).localeCompare(String(a.scheduled_at)) || b.match_id - a.match_id);
    const played = wins + losses;
    return {
      robot: { ...robot, first_name: owner?.first_name, display_name: owner?.display_name, username: owner?.username },
      played, wins, losses, win_rate: played ? wins / played * 100 : 0, history: history.slice(0, 10),
    };
  },
});

/** Ranking legado con puntos (3 por victoria), conservando robots sin partidas. */
export const getGlobalRanking = internalQuery({
  args: {},
  handler: async (ctx) => {
    const [robots, matches, results] = await Promise.all([
      ctx.db.query("robots").collect(), ctx.db.query("matches").collect(), ctx.db.query("results").collect(),
    ]);
    const ranking = new Map<number, any>();
    const byName = new Map<string, any[]>();
    for (const robot of robots) {
      const row = { robot_id: robot.id, name: robot.name, played: 0, wins: 0, losses: 0, points: 0, win_rate: 0 };
      ranking.set(robot.id, row);
      const key = robot.name.trim().toLocaleLowerCase();
      const group = byName.get(key) ?? []; group.push(row); byName.set(key, group);
    }
    const resultMap = new Map(results.map(row => [row.match_id, row]));
    for (const match of matches) {
      if (match.status !== "finished") continue;
      const result: any = resultMap.get(match.id);
      if (!result) continue;
      if (match.robot_a_id !== undefined || match.robot_b_id !== undefined) {
        if (match.robot_a_id === undefined || match.robot_b_id === undefined) continue;
        const a = ranking.get(match.robot_a_id), b = ranking.get(match.robot_b_id);
        if (!a || !b || a.robot_id === b.robot_id || result.winner_robot_id === undefined) continue;
        const winner = ranking.get(result.winner_robot_id);
        if (winner !== a && winner !== b) continue;
        const loser = winner === a ? b : a;
        winner.played++; winner.wins++; winner.points += 3;
        loser.played++; loser.losses++;
      } else {
        const parts = match.title.split(/\s+vs\.?\s+/i);
        if (parts.length !== 2) continue;
        const left = parts[0].trim().toLocaleLowerCase(), right = parts[1].trim().toLocaleLowerCase();
        const winnerName = String(result.winner ?? "").trim().toLocaleLowerCase();
        if (left === right || ![left, right].includes(winnerName)) continue;
        const leftRows = byName.get(left) ?? [], rightRows = byName.get(right) ?? [];
        for (const row of leftRows) {
          row.played++;
          if (winnerName === left) { row.wins++; row.points += 3; } else row.losses++;
        }
        for (const row of rightRows) {
          row.played++;
          if (winnerName === right) { row.wins++; row.points += 3; } else row.losses++;
        }
      }
    }
    const rows = [...ranking.values()];
    for (const row of rows) row.win_rate = row.played ? row.wins / row.played * 100 : 0;
    return rows.sort((a, b) => b.points - a.points || b.wins - a.wins ||
      b.win_rate - a.win_rate || b.played - a.played ||
      a.name.toLocaleLowerCase().localeCompare(b.name.toLocaleLowerCase()) || a.robot_id - b.robot_id);
  },
});


export const listAll = internalQuery({
  args: {},
  handler: async (ctx) => {
    const [robots, users] = await Promise.all([
      ctx.db.query("robots").collect(), ctx.db.query("users").collect(),
    ]);
    const owners = new Map(users.map(user => [user.telegram_id, user]));
    return robots.sort((a, b) => a.name.toLocaleLowerCase().localeCompare(b.name.toLocaleLowerCase()) || a.id - b.id).map(robot => {
      const owner = owners.get(robot.owner_telegram_id);
      return {
        ...robot, first_name: owner?.first_name, display_name: owner?.display_name,
        username: owner?.username,
      };
    });
  },
});
