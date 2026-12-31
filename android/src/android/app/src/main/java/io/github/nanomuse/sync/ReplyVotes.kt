package io.github.nanomuse.sync

import org.json.JSONObject

/** A thumb on a reply: `up` or `down`, with one of the reason codes after a thumb down. */
data class ReplyVote(val vote: String, val reason: String = "")

/**
 * The person's thumbs on replies (relay 0.36, docs/cloud.md "Conversation sync"), by the row
 * they are on: what is known of them, and what the relay has not heard of yet. A thumb set
 * without a network waits here and goes up with the next push; the later vote stands, whichever
 * device it comes from. Kept as one value of the store's meta table.
 */
data class ReplyVotes(
    val known: Map<String, ReplyVote> = emptyMap(),
    val waiting: Map<String, Waiting> = emptyMap(),
) {
    /** [vote] is empty for a thumb taken back; [at] in Unix seconds. */
    data class Waiting(val sessionId: String, val vote: String, val reason: String, val at: Long)

    fun set(sessionId: String, row: String, vote: ReplyVote?, at: Long) = ReplyVotes(
        if (vote == null) known - row else known + (row to vote),
        waiting + (row to Waiting(sessionId, vote?.vote.orEmpty(), vote?.reason.orEmpty(), at)),
    )

    /** What another device said of [row]. A thumb set here that has not gone up yet stands. */
    fun heard(row: String, vote: ReplyVote): ReplyVotes = when {
        row in waiting -> this
        vote.vote == "up" || vote.vote == "down" -> copy(known = known + (row to vote))
        else -> copy(known = known - row)
    }

    fun toJson(): String = JSONObject()
        .put("known", JSONObject().also { o -> known.forEach { (row, v) -> o.put(row, JSONObject().put("vote", v.vote).put("reason", v.reason)) } })
        .put("waiting", JSONObject().also { o ->
            waiting.forEach { (row, w) -> o.put(row, JSONObject().put("session", w.sessionId).put("vote", w.vote).put("reason", w.reason).put("at", w.at)) }
        })
        .toString()

    companion object {
        /** The relay's ceiling per request. */
        const val BATCH = 100
        /** How long a thumb waits for a reply the relay does not know yet: it can still be on its way. */
        const val PATIENCE_S = 3_600L

        fun parse(json: String?): ReplyVotes = runCatching {
            val o = JSONObject(json ?: return ReplyVotes())
            val known = o.optJSONObject("known") ?: JSONObject()
            val waiting = o.optJSONObject("waiting") ?: JSONObject()
            ReplyVotes(
                known.keys().asSequence().associateWith { k -> known.getJSONObject(k).let { ReplyVote(it.optString("vote"), it.optString("reason")) } },
                waiting.keys().asSequence().associateWith { k ->
                    waiting.getJSONObject(k).let { Waiting(it.optString("session"), it.optString("vote"), it.optString("reason"), it.optLong("at")) }
                },
            )
        }.getOrDefault(ReplyVotes())
    }
}
