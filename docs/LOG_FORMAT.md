# WeeChat IRC log format and interpretation guide

This document is a complete reference for the log format processed by pycl.
It is written to be consumed directly by an LLM as context prior to analysis.

---

## 1. General line structure

Each line has the form:

```
YYYY-MM-DD HH:MM:SS<TAB><field2><TAB><rest>
```

- The timestamp occupies exactly 19 characters (`YYYY-MM-DD HH:MM:SS`) followed by a tab (`\t`, 0x09).
- The file is sorted chronologically ascending.
- Encoding: UTF-8.
- The filename follows the convention `#channel.MM.YYYY.log` (e.g. `#madrid.04.2025.log`).

---

## 2. Line types by `<field2>`

| `field2` (trimmed) | Line type          | Semantics of `<rest>`                        |
|--------------------|--------------------|----------------------------------------------|
| `-!-`              | System event       | Event body (JOIN, PART, KICK, etc.)          |
| `*` or ` *`        | `/me` action       | `<nick> <action text>`                       |
| `[@+%]?<nick>`     | Ordinary message   | Message text                                 |

---

## 3. Ordinary messages

```
2025-04-01 00:00:08	Juggernaut-RAM	pero cuando el trueno estalle será demasiado tarde
2025-04-01 00:00:32	Chica_de_ayer	metáfora?
2025-04-01 00:00:45	[sildur]	A lo mejor es literal
```

- The nick may have a **mode prefix** before the name: `@` (operator), `%` (halfop), `+` (voice).
  Example: `+Titus` → prefix `+`, nick `Titus`.
- The nick without prefix is simply the username.

---

## 4. `/me` actions

Two formats exist in the log, **both** represent the same thing:

**Format A** — `field2` is `*` (with or without space):
```
2025-04-01 11:50:55	 *	Kida se sube al topic y deja caer algo
```
Reading: nick `Kida` performed the action "se sube al topic y deja caer algo".

**Format B** — `field2` is the nick, `<rest>` starts with `* `:
```
2025-04-16 07:45:51	ZiberthA	* Kkk
```
Reading: nick `ZiberthA` performed the action "Kkk".

---

## 5. System events (`field2 == "-!-"`)

### 5.1. JOIN — entering the channel

```
2025-04-01 00:00:05	-!-	HazdeTanaRainRelato (9DHAVDX4F@USS.SI6.dGpSIh.virtual) has joined #madrid
```
- `HazdeTanaRainRelato` entered channel `#madrid`.
- In parentheses: `ident@virtualhost` (see §6).

### 5.2. PART — voluntary departure

```
2025-04-01 00:00:14	-!-	HazdeTanaRainRelato (9DHAVDX4F@USS.SI6.dGpSIh.virtual) has left #madrid
```
- The user voluntarily left the channel.

### 5.3. QUIT — network disconnection

```
2025-04-01 00:00:01	-!-	Tio28xtio (QRhWK88Xe@4It.IOI.MhrbdS.virtual) has quit (Ping timeout: 120 seconds)
2025-04-01 00:00:02	-!-	moteroooo (mglUH91GL@UnA.1KS.hQSK04.virtual) has quit (Signed off)
```
- The reason is in parentheses at the end. It may contain URLs or additional parentheses.
- `Ping timeout` = disconnection due to lost signal.
- `Signed off` = clean client disconnection.
- `Quit: Connection closed` = the client explicitly closed the connection.

### 5.4. NICK — nick change

```
2025-04-01 00:00:35	-!-	Lobo}Torpe is now known as casda49
```
- `Lobo}Torpe` and `casda49` are **the same person** from that point on.
- Nick changes are frequent and must be tracked to correctly identify actors.

### 5.5. KICK — channel expulsion

```
2025-04-13 18:34:21	-!-	Shinnosuke has kicked CULAZAGAY36 (Canal no adecuado para sus intenciones.)
```
- `Shinnosuke` (operator) expelled `CULAZAGAY36`.
- The reason appears in parentheses. It may contain brackets, URLs, etc.
- Only nicks with prefix `@` (operator) or `%` (halfop) can execute kicks.

### 5.6. MODE — channel mode change

```
2025-04-13 18:35:00	-!-	Mode #madrid [-b Villavicios39sexoya!*@*] by ullapool.chathispano.com
2025-04-13 18:35:10	-!-	Mode #madrid [+b *CULAZA*!*@*] by Shinnosuke
```
- The modifier in brackets indicates what was activated (`+`) or deactivated (`-`).
- `setter` can be a **server** (`ullapool.chathispano.com`) or an operator nick.
- Common modes relevant to moderation:
  - `+b <mask>` — ban; `mask` can be `nick!ident@host` or wildcard like `*CULAZA*!*@*`
  - `-b <mask>` — remove ban
  - `+k <key>` — channel with password
  - `+m` — moderated channel (only voiced users can speak)
  - `+R` — registered nicks only
  - `+l <limit>` — user limit

### 5.7. TOPIC — channel topic

```
2025-04-01 00:10:00	-!-	Topic for #madrid is "Bienvenidos a #madrid - Chat general"
2025-04-01 00:00:00	-!-	Topic set by shula on Thu, 06 Mar 2025 10:42:18
```

---

## 6. Host format (virtualhost)

The ChatHispano network uses **virtualhosts** to hide real IPs. The field in parentheses in JOIN/PART/QUIT has the form:

```
ident@segment1.segment2.segment3.virtual
```

- `ident` is an alphanumeric string generated at connection time.
- The segments are parts derived from the real IP, but not the IP in plaintext.
- Hosts `.v6` correspond to IPv6 connections.
- Custom hosts (e.g. `android@tu.madre.por.si.acaso`) are configured by the user or the network.

**For forensic analysis:** the host is used to correlate whether two nicks share the same network connection. Two nicks with the same `ident@host` are very likely the same person from the same client or IP.

---

## 7. IRC nick charset

IRC nicks allow letters, digits, and the special characters: ``- [ ] \ ` ^ _ { | }``.

Real examples in this log:
- `Raton{SinLuces97`
- `Lobo}Torpe`
- `akane{ZDK}`
- `Rinoceronte{Humilde`
- `Baronesa_CD_activ`
- `[sildur]`
- `Aguila{Tenaz`

Nicks are **case-insensitive** in IRC: `Alice`, `alice`, and `ALICE` are the same user.

---

## 8. Mode prefixes and operator hierarchy

| Prefix | Role       | Key permissions                                        |
|--------|------------|--------------------------------------------------------|
| `@`    | Operator   | Kick, ban, mode changes, channel management            |
| `%`    | Halfop     | Kick non-ops; limited permissions                      |
| `+`    | Voice      | Speak in +m channels (moderated); no moderation rights |
| *(none)* | Regular user | Can only speak if the channel allows it              |

In a transcript, if you see `@Shinnosuke` in a message, it means `Shinnosuke` had operator privileges at that point. The prefix can change during the session (e.g. if someone grants or removes op).

---

## 9. IRC conversation: how to read it

IRC has no threads. The conversation is linear and context is inferred by:

1. **Temporal proximity**: consecutive messages within a few seconds are usually part of the same exchange.
2. **Direct mention**: the pattern `nick: message` or `nick, message` at the start of a message indicates the author is explicitly addressing `nick`.
3. **Thematic context**: a message without a direct mention may be a response to the previous one if the topic is coherent.
4. **Parallel conversations**: in channels with many users it is common for several exchanges to develop simultaneously interleaved. A message that seems unrelated to the previous one may belong to another thread.

---

## 10. Patterns relevant for forensic analysis

### Tracking a person through nick changes

If a user changes nick, **all their previous and subsequent messages** correspond to the same person. Look for `is now known as` events to build the complete alias chain.

Example:
```
00:00:25	-!-	Lobo}Torpe ... has joined #madrid
00:00:35	-!-	Lobo}Torpe is now known as casda49
00:00:51	-!-	casda49 ... has left #madrid
```
`Lobo}Torpe` and `casda49` are the same person.

### Host correlation

If two different nicks have the same `ident@host` in their JOIN/PART/QUIT events, they are probably the same person reconnecting or using two clients from the same network.

### Conflict escalation

Typical escalation signals:
- Increased message frequency between two users in a short time.
- Tone shift from descriptive to imperative or insulting.
- Third parties intervening and taking sides.
- Kick or ban executed by an operator.
- The kicked user rejoins immediately (JOIN immediately after KICK).

### Ban and its effectiveness

A ban `+b nick!*@*` only prevents reconnection if the user tries to join with that exact nick. A ban `+b *CULAZA*!*@*` with wildcards is broader. A banned user who rejoins with a different nick from the same IP may bypass the ban if it doesn't cover their host.

### +b vs KICK

- **KICK** expels from the channel, but the user can rejoin immediately.
- **+b** prevents entry. Without +b, a kick is ineffective against a determined user.
- A KICK followed by JOIN within seconds indicates no ban was applied.

---

## 11. Annotated example

```
18:30:00  -!-  Alice (abc@123.virtual) has joined #madrid          ← Alice joins
18:30:05  Bob  hola a todos                                         ← ordinary message from Bob
18:30:10  @Shinnosuke  Bob: por favor, lee el tema                 ← op addresses Bob
18:30:15  Bob  no me da la gana                                     ← confrontational response
18:30:20  -!-  Shinnosuke has kicked Bob (Falta de respeto)        ← op kicks Bob
18:30:22  -!-  Bob (xyz@456.virtual) has joined #madrid            ← Bob rejoins (no ban)
18:30:25  Bob  muy bonito                                           ← reoffending
18:30:30  -!-  Mode #madrid [+b *Bob*!*@*] by Shinnosuke           ← ban applied
18:30:31  -!-  Bob (xyz@456.virtual) has left #madrid              ← Bob cannot stay
```

Forensic reading: Operator `Shinnosuke` first attempted a kick without a ban; upon `Bob`'s immediate rejoin and sarcastic comment, applied the ban. The sequence shows a proportionate and graduated response.

---

## 12. Format limitations

- **No prior history**: the log has a temporal cut; what happened before the file start is not visible.
- **Untraced nick**: if a user used other nicks before the analysed window, those aliases are unknown unless there is a NICK event within the slice.
- **Client synchrony**: timestamps are from the server; high-lag clients may appear to respond "late".
- **Deleted content**: IRC does not record message edits or deletions.
