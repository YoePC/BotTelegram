import { internalMutation, internalQuery } from "./_generated/server";
import { v } from "convex/values";

const now = () => new Date().toISOString();

async function nextId(ctx: any, table: "matches" | "streams" | "results" | "wallet_transactions" | "bet_commissions" | "audit_logs") {
  const last = await ctx.db.query(table).withIndex("by_legacy_id").order("desc").first();
  return (last?.id ?? 0) + 1;
}

async function audit(ctx: any, adminId: number, action: string, targetId: number, details: string) {
  await ctx.db.insert("audit_logs", {
    id: await nextId(ctx, "audit_logs"), admin_id: adminId, action,
    target_id: targetId, details, created_at: now(),
  });
}

export const create = internalMutation({
  args: {
    title: v.string(), game: v.string(), scheduled_at: v.string(),
    admin_id: v.number(), competition_id: v.optional(v.number()),
    robot_a_id: v.optional(v.number()), robot_b_id: v.optional(v.number()),
  },
  handler: async (ctx, args) => {
    const title = args.title.trim();
    const game = args.game.trim();
    if (!title || title.length > 200 || !game || game.length > 80) {
      throw new Error("Título o juego no válido.");
    }
    if (!Number.isFinite(Date.parse(args.scheduled_at))) throw new Error("Fecha programada no válida.");
    if (!Number.isSafeInteger(args.admin_id) || args.admin_id <= 0) throw new Error("Administrador no válido.");
    if ((args.robot_a_id === undefined) !== (args.robot_b_id === undefined)) {
      throw new Error("Debes indicar ambos robots participantes.");
    }
    if (args.robot_a_id !== undefined &&
        (!Number.isSafeInteger(args.robot_a_id) || args.robot_a_id <= 0 ||
         !Number.isSafeInteger(args.robot_b_id) || args.robot_b_id! <= 0)) {
      throw new Error("IDs de robots no válidos.");
    }
    if (args.robot_a_id !== undefined && args.robot_a_id === args.robot_b_id) {
      throw new Error("Los dos participantes deben ser robots distintos.");
    }
    let participantA: any = null;
    let participantB: any = null;
    if (args.robot_a_id !== undefined && args.robot_b_id !== undefined) {
      participantA = await ctx.db.query("robots")
        .withIndex("by_legacy_id", q => q.eq("id", args.robot_a_id!)).unique();
      participantB = await ctx.db.query("robots")
        .withIndex("by_legacy_id", q => q.eq("id", args.robot_b_id!)).unique();
      if (!participantA || !participantB) return "robot_not_found";
    }
    if (args.competition_id !== undefined) {
      const competition = await ctx.db.query("competitions")
        .withIndex("by_legacy_id", q => q.eq("id", args.competition_id!)).unique();
      if (!competition) return "competition_not_found";
      if (!["registration", "active"].includes(competition.status)) return "competition_inactive";
      if (args.robot_a_id !== undefined && args.robot_b_id !== undefined) {
        const [registrationA, registrationB] = await Promise.all([
          ctx.db.query("competition_robots").withIndex("by_competition_robot", q =>
            q.eq("competition_id", args.competition_id!).eq("robot_id", args.robot_a_id!)).unique(),
          ctx.db.query("competition_robots").withIndex("by_competition_robot", q =>
            q.eq("competition_id", args.competition_id!).eq("robot_id", args.robot_b_id!)).unique(),
        ]);
        if (!registrationA || !registrationB) return "robots_not_registered";
      }
    }
    const id = await nextId(ctx, "matches");
    await ctx.db.insert("matches", {
      id, title, game, scheduled_at: args.scheduled_at, status: "scheduled",
      created_by: args.admin_id, created_at: now(), competition_id: args.competition_id,
      robot_a_id: args.robot_a_id, robot_b_id: args.robot_b_id,
    });
    await audit(ctx, args.admin_id, "create_match", id, title);
    return id;
  },
});

export const list = internalQuery({
  args: { limit: v.optional(v.number()), include_all: v.optional(v.boolean()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    let rows = await ctx.db.query("matches").collect();
    if (!args.include_all) rows = rows.filter(row => ["scheduled", "live"].includes(row.status));
    rows.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at) || a.id - b.id);
    const competitions = await ctx.db.query("competitions").collect();
    const names = new Map(competitions.map(row => [row.id, row.name]));
    return rows.slice(0, limit).map(row => ({
      ...row, competition_name: row.competition_id === undefined ? undefined : names.get(row.competition_id),
    }));
  },
});

export const listByCompetition = internalQuery({
  args: { competition_id: v.number() },
  handler: async (ctx, args) => {
    const matches = await ctx.db.query("matches")
      .withIndex("by_competition", q => q.eq("competition_id", args.competition_id)).collect();
    const results = await ctx.db.query("results").collect();
    const byMatch = new Map(results.map(row => [row.match_id, row]));
    matches.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at) || a.id - b.id);
    return matches.map(row => ({
      ...row, winner: byMatch.get(row.id)?.winner,
      result_details: byMatch.get(row.id)?.details,
    }));
  },
});

export const listResults = internalQuery({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    const results = await ctx.db.query("results").collect();
    const matches = await ctx.db.query("matches").collect();
    const byMatch = new Map(matches.map(row => [row.id, row]));
    return results
      .filter(row => byMatch.has(row.match_id))
      .sort((a, b) => b.id - a.id)
      .slice(0, limit)
      .map(row => {
        const match = byMatch.get(row.match_id)!;
        return {
          ...row,
          title: match.title,
          game: match.game,
        };
      });
  },
});

export const getForBetting = internalQuery({
  args: { match_id: v.number() },
  handler: async (ctx, args) => {
    const match = await ctx.db.query("matches")
      .withIndex("by_legacy_id", q => q.eq("id", args.match_id)).unique();
    if (!match) return null;
    let competition_status: string | null = null;
    if (match.competition_id !== undefined) {
      const competition = await ctx.db.query("competitions")
        .withIndex("by_legacy_id", q => q.eq("id", match.competition_id!)).unique();
      competition_status = competition?.status ?? "missing";
    }
    return {
      id: match.id, title: match.title, status: match.status,
      scheduled_at: match.scheduled_at, competition_status,
      robot_a_id: match.robot_a_id, robot_b_id: match.robot_b_id,
      winner_robot_id: match.winner_robot_id,
    };
  },
});

export const addStream = internalMutation({
  args: { match_id: v.number(), platform: v.string(), url: v.string(), admin_id: v.number() },
  handler: async (ctx, args) => {
    const match = await ctx.db.query("matches")
      .withIndex("by_legacy_id", q => q.eq("id", args.match_id)).unique();
    if (!match) return false;
    const platform = args.platform.trim();
    const url = args.url.trim();
    let parsed: URL;
    try { parsed = new URL(url); } catch { throw new Error("URL de transmisión no válida."); }
    if (!["https:", "http:"].includes(parsed.protocol) || !platform || platform.length > 50) {
      throw new Error("Plataforma o URL no válida.");
    }
    const id = await nextId(ctx, "streams");
    await ctx.db.insert("streams", {
      id, match_id: args.match_id, platform, url, created_by: args.admin_id, created_at: now(),
    });
    await audit(ctx, args.admin_id, "add_stream", args.match_id, platform);
    return true;
  },
});

export const listStreams = internalQuery({
  args: { limit: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const limit = Math.max(1, Math.min(100, Math.floor(args.limit ?? 10)));
    const streams = await ctx.db.query("streams").collect();
    const matches = await ctx.db.query("matches").collect();
    const titles = new Map(matches.map(row => [row.id, row.title]));
    return streams.filter(row => titles.has(row.match_id))
      .sort((a, b) => b.id - a.id).slice(0, limit)
      .map(row => ({ ...row, title: titles.get(row.match_id) }));
  },
});

export const setLive = internalMutation({
  args: { match_id: v.number(), admin_id: v.number() },
  handler: async (ctx, args) => {
    const match = await ctx.db.query("matches")
      .withIndex("by_legacy_id", q => q.eq("id", args.match_id)).unique();
    if (!match) return { status: "not_found", refunded: 0 };
    if (match.status !== "scheduled") return { status: "invalid_status", refunded: 0 };
    const bets = await ctx.db.query("bets")
      .withIndex("by_match", q => q.eq("match_id", args.match_id)).collect();
    let refunded = 0;
    const balances = new Map<number, { wallet: any; balance: number }>();
    for (const bet of bets.filter(row => row.status === "waiting")) {
      let entry = balances.get(bet.user_id);
      if (!entry) {
        const wallet = await ctx.db.query("wallets")
          .withIndex("by_telegram_id", q => q.eq("telegram_id", bet.user_id)).unique();
        if (wallet) {
          entry = { wallet, balance: wallet.balance };
          balances.set(bet.user_id, entry);
        }
      }
      if (entry) entry.balance += bet.amount;
      await ctx.db.insert("wallet_transactions", {
        id: await nextId(ctx, "wallet_transactions"), user_id: bet.user_id,
        amount: bet.amount, kind: "refund",
        details: `Reembolso: el Tope #${args.match_id} comenzó sin rival`, created_at: now(),
      });
      await ctx.db.patch(bet._id, { status: "refunded", settled_at: now() });
      refunded++;
    }
    for (const entry of balances.values()) {
      await ctx.db.patch(entry.wallet._id, { balance: entry.balance });
    }
    await ctx.db.patch(match._id, { status: "live" });
    await audit(ctx, args.admin_id, "start_match", args.match_id, "Apuestas cerradas");
    return { status: "ok", refunded };
  },
});

export const publishResult = internalMutation({
  args: { match_id: v.number(), winner: v.string(), details: v.string(), admin_id: v.number(), winner_robot_id: v.optional(v.number()) },
  handler: async (ctx, args) => {
    const match = await ctx.db.query("matches")
      .withIndex("by_legacy_id", q => q.eq("id", args.match_id)).unique();
    if (!match) return "not_found";
    if (match.status === "finished") return "already_finished";
    const winner = args.winner.trim();
    const normalized = winner.toLocaleLowerCase();
    const draw = ["empate", "cancelado", "cancelada"].includes(normalized);
    let left = "";
    let right = "";
    let winnerRobot: any = null;
    if (match.robot_a_id !== undefined || match.robot_b_id !== undefined) {
      if (match.robot_a_id === undefined || match.robot_b_id === undefined) return "invalid_match_participants";
      if (draw) {
        if (args.winner_robot_id !== undefined) return "invalid_winner";
      } else {
        if (args.winner_robot_id === undefined) return "winner_robot_required";
        if (![match.robot_a_id, match.robot_b_id].includes(args.winner_robot_id)) return "invalid_winner";
        winnerRobot = await ctx.db.query("robots")
          .withIndex("by_legacy_id", q => q.eq("id", args.winner_robot_id!)).unique();
        if (!winnerRobot) return "invalid_winner";
        if (winner && normalized !== winnerRobot.name.trim().toLocaleLowerCase()) return "invalid_winner";
      }
      const robotA = await ctx.db.query("robots")
        .withIndex("by_legacy_id", q => q.eq("id", match.robot_a_id!)).unique();
      const robotB = await ctx.db.query("robots")
        .withIndex("by_legacy_id", q => q.eq("id", match.robot_b_id!)).unique();
      if (!robotA || !robotB) return "invalid_match_participants";
      left = robotA.name.trim().toLocaleLowerCase();
      right = robotB.name.trim().toLocaleLowerCase();
    } else {
      if (args.winner_robot_id !== undefined) return "invalid_winner";
      const parts = match.title.split(/\s+vs\.?\s+/i);
      if (parts.length !== 2) return "invalid_match_title";
      left = parts[0].trim().toLocaleLowerCase();
      right = parts[1].trim().toLocaleLowerCase();
      if (!draw && normalized !== left && normalized !== right) return "invalid_winner";
    }
    const resultWinner = winnerRobot ? winnerRobot.name : winner;

    const allBets = await ctx.db.query("bets")
      .withIndex("by_match", q => q.eq("match_id", args.match_id)).collect();
    const active = allBets.filter(row => ["waiting", "matched"].includes(row.status));
    const byId = new Map(allBets.map(row => [row.id, row]));
    const wallets = new Map<number, any>();
    const balances = new Map<number, number>();
    for (const bet of active) {
      if (!wallets.has(bet.user_id)) {
        const wallet = await ctx.db.query("wallets")
          .withIndex("by_telegram_id", q => q.eq("telegram_id", bet.user_id)).unique();
        wallets.set(bet.user_id, wallet);
        if (wallet) balances.set(bet.user_id, wallet.balance);
      }
    }
    const refund = async (bet: typeof active[number], reason: string) => {
      const wallet = wallets.get(bet.user_id);
      if (wallet) balances.set(bet.user_id, (balances.get(bet.user_id) ?? 0) + bet.amount);
      await ctx.db.insert("wallet_transactions", {
        id: await nextId(ctx, "wallet_transactions"), user_id: bet.user_id,
        amount: bet.amount, kind: "refund", details: reason, created_at: now(),
      });
      await ctx.db.patch(bet._id, { status: "refunded", settled_at: now() });
    };

    if (draw) {
      for (const bet of active) await refund(bet, `Reembolso por empate/cancelación del Tope #${args.match_id}`);
    } else {
      for (const bet of active.filter(row => row.status === "waiting")) {
        await refund(bet, `Apuesta sin rival; reembolso del Tope #${args.match_id}`);
      }
      const paired = active.filter(row =>
        row.status === "matched" && row.opponent_bet_id !== undefined && row.id < row.opponent_bet_id);
      for (const bet of paired) {
        const opponent = byId.get(bet.opponent_bet_id!);
        if (!opponent || opponent.status !== "matched" || opponent.opponent_bet_id !== bet.id) {
          throw new Error("La pareja de apuestas tiene un estado inconsistente; no se publicó el resultado.");
        }
        const winningSide = winnerRobot ? (args.winner_robot_id === match.robot_a_id ? "A" : "B") : (normalized === left ? "A" : "B");
        const winnerBet = bet.robot_side === winningSide ? bet : opponent;
        const payout = Math.floor(bet.amount * 19 / 10);
        const commission = bet.amount * 2 - payout;
        const wallet = wallets.get(winnerBet.user_id);
        if (!wallet) throw new Error("No se encontró la billetera virtual del ganador.");
        balances.set(winnerBet.user_id, (balances.get(winnerBet.user_id) ?? 0) + payout);
        await ctx.db.insert("wallet_transactions", {
          id: await nextId(ctx, "wallet_transactions"), user_id: winnerBet.user_id,
          amount: payout, kind: "bet_prize",
          details: `Premio por apuesta ganadora en Tope #${args.match_id}`, created_at: now(),
        });
        await ctx.db.insert("bet_commissions", {
          id: await nextId(ctx, "bet_commissions"), match_id: args.match_id,
          bet_id: winnerBet.id, amount: commission, created_at: now(),
        });
        await ctx.db.insert("wallet_transactions", {
          id: await nextId(ctx, "wallet_transactions"), amount: commission,
          kind: "admin_commission", details: `Comisión del Tope #${args.match_id}`, created_at: now(),
        });
        await ctx.db.patch(bet._id, {
          status: bet.user_id === winnerBet.user_id ? "won" : "lost", settled_at: now(),
        });
        await ctx.db.patch(opponent._id, {
          status: opponent.user_id === winnerBet.user_id ? "won" : "lost", settled_at: now(),
        });
      }
    }

    for (const [userId, wallet] of wallets) {
      if (!wallet) continue;
      const balance = balances.get(userId) ?? wallet.balance;
      await ctx.db.patch(wallet._id, { balance });
      if (balance === 0 && !wallet.depleted_at) {
        const remaining = await ctx.db.query("bets")
          .withIndex("by_user", q => q.eq("user_id", userId)).collect();
        if (!remaining.some(row => ["waiting", "matched"].includes(row.status))) {
          await ctx.db.patch(wallet._id, { depleted_at: now() });
        }
      }
    }
    await ctx.db.insert("results", {
      id: await nextId(ctx, "results"), match_id: args.match_id, winner: resultWinner,
      details: args.details, published_by: args.admin_id, created_at: now(),
      winner_robot_id: args.winner_robot_id,
    });
    await ctx.db.patch(match._id, { status: "finished", winner_robot_id: args.winner_robot_id });
    await audit(ctx, args.admin_id, "publish_result", args.match_id, resultWinner);
    return "ok";
  },
});
