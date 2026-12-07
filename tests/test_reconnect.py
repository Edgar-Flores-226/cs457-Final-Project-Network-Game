"""Sprint 5: stateful disconnect and reconnect (assignment section 2.2).

A dropped player is TEMPORARILY_DISCONNECTED: the game pauses, state is
kept in memory, the opponent is told, and re-connecting with the same alias
restores the seat and sends STATE_RESUME to both players.
"""
import time

import server as srv
from tests.helpers import ServerTestCase
from tests.test_server import play_move


def expect_resume(client, **expected):
    """Read a STATE_RESUME and check the named payload fields."""
    msg = client.expect("STATE_RESUME")
    for key, value in expected.items():
        assert msg["payload"][key] == value, (key, msg["payload"])
    return msg["payload"]


class DropTests(ServerTestCase):
    """What the server does the moment a player drops."""

    def test_drop_holds_state_and_notifies_opponent(self):
        p1, p2 = self.start_game("Alice", "Bob")
        play_move(p1, p2, 3)
        p2.abort()  # RST: Bob's window was killed
        notice = p1.expect_notice("Player_2 (Bob) disconnected")
        payload = notice["payload"]
        self.assertIn("Waiting for reconnect", payload["notice"])
        self.assertEqual(payload["board"][5], "...X...")  # board kept
        self.assertEqual(payload["move_number"], 1)
        self.assertEqual(payload["next_turn"], "Player_2")
        self.assertEqual(payload["last_move"]["col"], 3)
        self.assertTrue(self.wait_until(
            lambda: srv.server.session is not None
            and srv.server.session.players["Player_2"].status
            == srv.TEMPORARILY_DISCONNECTED))
        self.assertEqual(srv.server.session.state,
                         srv.State.WAITING_RECONNECT)

    def test_notice_before_any_move_has_null_last_move(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.close()
        notice = p1.expect_notice()
        self.assertIsNone(notice["payload"]["last_move"])

    def test_game_is_not_deleted_on_drop(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p1.close()
        p2.expect_notice()
        time.sleep(0.3)
        self.assertIsNotNone(srv.server.session)  # still held in memory

    def test_moves_are_rejected_while_opponent_is_away(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        p1.move(3)  # Player 1 is active, but the game is paused
        err = p1.expect_error("WRONG_STATE")
        self.assertIn("paused", err["payload"]["message"])
        self.assertEqual(srv.server.session.move_number, 0)  # no change

    def test_graceful_quit_forfeits_immediately(self):
        # DISCONNECT is a deliberate quit: no grace period.
        p1, p2 = self.start_game("Alice", "Bob")
        p2.send("DISCONNECT", {"reason": "QUIT"})
        over = p1.expect("GAME_OVER")
        self.assertEqual(over["payload"]["result"], "FORFEIT")
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))

    def test_lobby_drop_has_no_grace_period(self):
        c = self.client("Alice")
        c.connect()
        c.expect("LOBBY_WAIT")
        c.close()
        self.assertTrue(self.wait_until(lambda: srv.server.lobby is None))


class ReconnectTests(ServerTestCase):
    """Re-connecting with the same alias restores the seat."""

    def test_reconnect_resumes_for_both_players(self):
        p1, p2 = self.start_game("Alice", "Bob")
        play_move(p1, p2, 3)  # board has one X, Bob (O) to move
        p2.abort()
        p1.expect_notice()

        bob2 = self.reconnect("Bob")  # "client.py -a Bob" again
        mine = expect_resume(
            bob2, you="Player_2", symbol="O", opponent_alias="Alice",
            next_turn="Player_2", move_number=1, opponent_connected=True,
            scores={"Player_1": 0, "Player_2": 0})
        self.assertEqual(mine["board"][5], "...X...")
        self.assertEqual(mine["last_move"]["col"], 3)
        theirs = expect_resume(
            p1, you="Player_1", symbol="X", opponent_alias="Bob",
            next_turn="Player_2", move_number=1, opponent_connected=True)
        self.assertEqual(theirs["board"], mine["board"])  # same snapshot
        self.assertEqual(srv.server.session.state, srv.State.PLAYER_TURN)

    def test_game_continues_after_reconnect(self):
        p1, p2 = self.start_game("Alice", "Bob")
        play_move(p1, p2, 3)
        p2.abort()
        p1.expect_notice()
        bob2 = self.reconnect("Bob")
        bob2.expect("STATE_RESUME")
        p1.expect("STATE_RESUME")
        bob2.player_id = "Player_2"
        payload = play_move(bob2, p1, 4)  # Bob's turn, new socket
        self.assertEqual(payload["move_number"], 2)
        self.assertEqual(payload["board"][5], "...XO..")
        self.assertEqual(payload["next_turn"], "Player_1")
        play_move(p1, bob2, 0)  # and Alice continues normally

    def test_reconnect_when_it_was_the_droppers_turn(self):
        p1, p2 = self.start_game("Alice", "Bob")  # Alice is active
        p1.abort()
        p2.expect_notice()
        alice2 = self.reconnect("Alice")
        expect_resume(alice2, you="Player_1", next_turn="Player_1",
                      move_number=0)
        expect_resume(p2, you="Player_2", next_turn="Player_1")
        alice2.player_id = "Player_1"
        play_move(alice2, p2, 2)

    def test_moves_work_again_after_the_opponent_returns(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        p1.move(3)
        p1.expect_error("WRONG_STATE")  # paused
        bob2 = self.reconnect("Bob")
        bob2.expect("STATE_RESUME")
        p1.expect("STATE_RESUME")
        play_move(p1, bob2, 3)  # unpaused: Alice's move now counts

    def test_reconnect_cancels_the_grace_timer(self):
        self.set_grace(0.6)
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        time.sleep(0.2)
        bob2 = self.reconnect("Bob")
        bob2.expect("STATE_RESUME")
        p1.expect("STATE_RESUME")
        time.sleep(1.0)  # well past the original deadline
        self.assertIsNotNone(srv.server.session)  # no forfeit happened
        p1.player_id = "Player_1"
        play_move(p1, bob2, 3)

    def test_can_drop_and_return_repeatedly(self):
        p1, p2 = self.start_game("Alice", "Bob")
        play_move(p1, p2, 3)
        current = p2
        for round_no in range(3):
            current.abort()
            p1.expect_notice()
            current = self.reconnect("Bob")
            payload = expect_resume(current, move_number=1,
                                    next_turn="Player_2")["board"]
            self.assertEqual(payload[5], "...X...")  # never loses state
            p1.expect("STATE_RESUME")
            time.sleep(0.15)  # let the stale old thread finish
            self.assertEqual(
                srv.server.session.players["Player_2"].status,
                srv.CONNECTED)  # a late EOF must not disturb the new seat
        current.player_id = "Player_2"
        play_move(current, p1, 4)

    def test_scores_survive_in_resume(self):
        p1, p2 = self.start_game("Alice", "Bob")  # game 1: Alice wins
        for _ in range(3):
            play_move(p1, p2, 0)
            play_move(p2, p1, 1)
        p1.move(0)
        p1.expect("GAME_OVER")
        p2.expect("GAME_OVER")
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))
        time.sleep(0.2)
        p1, p2 = self.start_game("Alice", "Bob")  # game 2
        play_move(p1, p2, 3)
        p2.abort()
        p1.expect_notice()
        bob2 = self.reconnect("Bob")
        expect_resume(bob2, scores={"Player_1": 1, "Player_2": 0})

    def test_fatal_frame_error_still_allows_reconnect(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.send_raw(b"\xff\xff\xff\xff")
        p2.expect_error("FRAME_TOO_LARGE", fatal=True)
        p1.expect_notice()
        bob2 = self.reconnect("Bob")
        expect_resume(bob2, you="Player_2")


class RefusalTests(ServerTestCase):
    """Only the dropped seat's alias may take it back."""

    def test_stranger_cannot_take_the_seat(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        mallory = self.reconnect("Mallory")
        mallory.expect_error("GAME_FULL", fatal=True)
        bob2 = self.reconnect("Bob")  # the real Bob still can
        expect_resume(bob2, you="Player_2")

    def test_same_alias_from_another_ip_cannot_take_the_seat(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        with srv.STATE_LOCK:  # pretend Bob originally came from elsewhere
            away = srv.server.session.players["Player_2"]
            real_addr = away.addr
            away.addr = ("10.9.9.9", real_addr[1])
        thief = self.reconnect("Bob")  # same alias, different address
        thief.expect_error("GAME_FULL", fatal=True)
        with srv.STATE_LOCK:  # the real owner comes back from his own IP
            away.addr = real_addr
        bob2 = self.reconnect("Bob")
        expect_resume(bob2, you="Player_2")

    def test_connected_player_cannot_be_hijacked(self):
        p1, p2 = self.start_game("Alice", "Bob")
        imposter = self.reconnect("Alice")  # Alice is still connected
        imposter.expect_error("GAME_FULL", fatal=True)
        play_move(p1, p2, 3)  # the real game is undisturbed

    def test_reconnect_after_the_game_ended_is_a_new_game(self):
        self.set_grace(0.3)
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        p1.expect("GAME_OVER")  # forfeit after the grace period
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))
        time.sleep(0.2)
        late = self.reconnect("Bob")
        late.expect("LOBBY_WAIT")  # too late: Bob starts afresh


class GraceExpiryTests(ServerTestCase):
    def test_expiry_forfeits_to_the_remaining_player(self):
        self.set_grace(0.5)
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        started = time.time()
        over = p1.expect("GAME_OVER")
        self.assertGreaterEqual(time.time() - started, 0.3)  # it waited
        payload = over["payload"]
        self.assertEqual(payload["result"], "FORFEIT")
        self.assertEqual(payload["winner"], "Player_1")
        self.assertEqual(payload["reason"], "OPPONENT_DISCONNECTED")
        self.assertEqual(payload["scores"], {"Player_1": 1, "Player_2": 0})
        self.assertEqual(srv.server.scoreboard["Bob"]["losses"], 1)
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))

    def test_both_away_game_is_abandoned_unscored(self):
        self.set_grace(0.4)
        p1, p2 = self.start_game("Alice", "Bob")
        p1.abort()
        p2.expect_notice()
        p2.abort()
        self.assertTrue(self.wait_until(lambda: srv.server.session is None,
                                        timeout=5))
        self.assertEqual(srv.server.scoreboard, {})

    def test_both_away_then_one_returns_waits_for_the_other(self):
        self.set_grace(5)
        p1, p2 = self.start_game("Alice", "Bob")
        p1.abort()
        p2.expect_notice()
        p2.abort()
        self.assertTrue(self.wait_until(
            lambda: all(not p.is_connected for p in
                        srv.server.session.players.values())))
        alice2 = self.reconnect("Alice")
        expect_resume(alice2, you="Player_1", opponent_connected=False)
        alice2.move(3)
        alice2.expect_error("WRONG_STATE")  # still paused: Bob is away
        bob2 = self.reconnect("Bob")
        expect_resume(bob2, you="Player_2", opponent_connected=True)
        expect_resume(alice2, you="Player_1", opponent_connected=True)
        alice2.player_id = "Player_1"
        play_move(alice2, bob2, 3)  # both back: play resumes

    def test_quitting_while_the_opponent_is_away_abandons(self):
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        p1.send("DISCONNECT", {"reason": "QUIT"})
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))
        self.assertEqual(srv.server.scoreboard, {})  # no one to award

    def test_stale_timer_from_an_old_game_is_harmless(self):
        self.set_grace(0.4)
        p1, p2 = self.start_game("Alice", "Bob")
        p2.abort()
        p1.expect_notice()
        p1.send("DISCONNECT", {"reason": "QUIT"})  # ends game; timer lives
        self.assertTrue(self.wait_until(lambda: srv.server.session is None))
        time.sleep(0.2)
        c, d = self.start_game("Carol", "Dave")  # a brand-new game
        time.sleep(0.6)  # the old timer's deadline passes meanwhile
        self.assertIsNotNone(srv.server.session)  # new game untouched
        play_move(c, d, 3)


if __name__ == "__main__":
    import unittest
    unittest.main()
