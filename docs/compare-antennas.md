# Compare antennas

<!-- help:replaces-page-guide -->

## What this page answers

**Which of two antennas (or power levels) gets out better, and by how much?**

It compares the reports from the same receivers while you switch between antenna A and antenna B. Because the same receivers hear both, everything that stays the same for both drops out, and what is left is the difference between the antennas.

## Before you begin

- **A test you have already run:** one transmitter, one band and one power, switched between two antennas, A and B.
  - **WSPR is the recommended test.** Both antennas get the same power and timing, and many receivers hear both.
  - **RBN is a quick check for CW.**
- **How long:** at least 8 to 12 transmissions (16 to 24 minutes); 16 to 28 is better. Repeat it on another day before you trust the result.
  - Shorter tests, down to 4 transmissions, can be read but may be too close to call.
- **Or skip all of this:** click **Show me an example** and open a real test first.

## Run a WSPR test

1. Connect your WSPR transmitter to an A/B coax switch, with antenna A on one output and B on the other. Keep the band, power and callsign the same.
2. A WSPR transmission lasts about 110 seconds of each 2-minute slot. Flip the switch in the short break between transmissions.
3. Switch in the order **A, B, B, A, A, B, B, A …** (recommended: each antenna gets the same mix of earlier and later turns, so a steady change in the band cancels out), or **A, B, A, B …** (simpler, but B always goes second). Always start on A, and note the time of the first transmission.
4. Run enough transmissions (see above).
5. Wait about five minutes after the last one.

**Check what your switch does to the antenna you are not using.** Many coax switches ground it. An unused antenna that is grounded (or left open) can inadvertently interfere with the one that is transmitting, skew its radiation pattern and even act like a parasitic element, and that can skew the result. How much depends on how far apart the antennas are, their polarization and whether they are resonant on that band. Keep them as far apart as practical, and remember the page cannot see this: it only sees what the receivers heard.

For a long test with one antenna for 30 minutes or an hour at a time, or for a quick CW check with RBN, see the Reference at the bottom.

## Get your first result

1. Open **Compare antennas** and click **Finished a test**. (**Testing now** shows how to run one; **Show me an example** lists real tests.)
2. In the sidebar, type your **Callsign** (the one your WSPR transmitter sends) and pick the **Date (UTC)**. Under **Filters**, set **Band** to the band you tested: the page compares one band at a time.
3. Click **Load spots**.
4. The page guesses how you switched. In **Check how this test was set up**, name your antennas if you like, then check **How did you switch antennas?**, **Transmissions in your test**, **Starting at (UTC)**, **Order** and the **Antenna** column against your notes. Fix any row that is wrong. A beam, dipole or doublet? Set **Directional antenna (optional)** too.
5. Click **This matches what I did: show the result**.
6. Read the pictures at the top first, then the **Quick look** right under them. The **Summary** card under them has the same result in words.

## Read the result

Click **Show me an example** and open *40m loop vs 20m dipole* (12 transmissions on 20m). The Summary says the dipole was stronger by **4.8 dB** (95% range 3.9 to 5.8 dB), measured at 158 receivers, and it was stronger in all 6 rounds. Read it like this:

- **How much:** the number and its range. Here the whole range is above zero, so the dipole really was stronger in this test. A range that crosses zero means too close to call.
- **How many receivers:** 189 receivers heard both antennas. The slider kept 160 of them (at least 2 reports on each antenna), and 158 of those heard both in the same pair of transmissions, so 158 were compared. A handful of receivers can mislead; a hundred or more give the number weight.
- **How consistent:** the dipole was stronger in 6 of 6 rounds (an A transmission and the B one after it). An antenna that is stronger in only some rounds points to changing conditions.
- **What it covers:** this test and the paths it sampled (here toward N, NE, E and NW). It does not mean the dipole is better in every direction or in every condition. Repeat the test on another day.

A side is called ahead only when the whole range is on its side of zero and the gap is at least 1 dB. A smaller gap is called *no meaningful difference*. That does not prove the antennas are identical.

### The picture summary

The answer as pictures, at the top of the result. Blue = A, orange = B.

- **One line:** the verdict, plus *but it depends on direction* when each antenna was stronger somewhere.
- **The map:** a dot = a station that heard both, in the louder side's colour. Bigger = bigger difference. A ring = heard only that one.
  - Shaded = a direction that is sure, and where the stations on the map agree. Its dB is in the nearest corner.
  - The map goes far enough for 9 in 10 stations. An arrow at the edge = a station farther away, with its country, in its true direction (the short way round the globe, so Australia can be west or northwest).
  - A wire antenna is drawn as a dashed line, a beam as an arrow, if you set one.
- **How much louder:** the needle is the average, the bright band its 95% range. Band clear of *even* → sure.
- **Who heard you:** a dot for each station: only A, both (grey), only B.
- **Same each time?** A bar for each pair of transmissions (3 pairs or more). Same way, same height → steady. Jumping → fading.

### The Quick look

A slim strip right under the pictures:

- **Main numbers:** the dB with its 95% range, and how many stations it rests on.
- **Who was louder, and where:** one thin bar per row. Blue to the left = A louder, orange to the right = B louder. Bar = average, line = 95% range. The number names the winner (*Doublet +3.5 dB*). ✓ = sure (the range is clear of zero). A grey row = not sure. Why: see [Directional antennas](#directional-antennas).
  - Rows: **Overall**, then the directions that stood out (or the front, sides and back of a directional antenna, if you set one), then **DX**. The number after each row's name is how many stations.
- **Compass rose:** the same colours by direction. A wire antenna is drawn as a dashed line, a beam as an arrow.
- **Counts:** A against B for *DX stations* and *Farthest*. ✔ = clearly more.

Under it, the **Summary** card says the answer in words. **Every number, and how sure it is** opens the whole result, and **What do these pictures mean?** explains the pictures in a few lines.

## Look deeper

The tabs under the result each answer a different question:

- **Result:** a scoreboard for each side, who heard you (with a map of the stations that heard only one; the lists and **DX by continent** are folded), a timeline of every spot, **Download report (PDF)**, **Numbers at a glance** and **Data used** (both folded).
- **Direction & distance:** a world map centred on you, coloured by which antenna is stronger in each direction and distance.
- **Receiver by receiver:** every station that heard both sides, with its relative gain, and the slider that sets how many reports a receiver needs on each antenna.
- **Linear average:** the same comparison averaging power instead of dB, as a cross-check.
- **Maps:** A's map and B's map side by side.

Other options:

- **Each antenna sent under its own callsign:** type the second one in **Second callsign (optional)**.
- **Different power on A and B:** the page corrects for it (**Correct for any power difference**).
- **A beam, dipole or doublet:** in **Directional antenna (optional)**, say which side it is, what kind, and tap which way it runs or points; a map shows it. The result is then also split by where that antenna should be best (see below).
- **Share it:** the link in the sidebar carries the whole test, so the person you send it to sees the same summary.

## What it cannot tell you

A short test, or few stations, gives a rough answer, and the page says so. The range shown is approximate: it does not include every source of error, such as changing band conditions or several receivers at one site. It compares what receivers heard, not the antennas' own patterns. It also cannot see how your two antennas affect each other. An antenna that is connected but not in use, for example grounded by the switch, can interfere with the other one, skew its radiation pattern or even act like a parasitic element.

## Your data

The app asks WSPR or RBN sources for spots of your callsign (or callsigns), and looks up where you are and where the receivers are. Public lookup results may be cached.

## Common questions

- **"Only one transmission was found."** An antenna test needs at least two. Spots take a few minutes to show up after you transmit, so try again shortly, or pick another day.
- **"These spots cover 2 bands."** Test one band at a time: pick it under **Filters → Band** in the sidebar.
- **"A is on 20m and B is on 40m."** That compares two bands, not two antennas. Use the same band for both.
- **An odd number of transmissions.** The last one has no partner and is left out. Use an even number.
- **"The newest transmission is less than 5 minutes old."** Not all its spots may be in yet. Click **Load spots** again after the time the page gives.
- **"Too close to call".** The data are not strong enough to separate the antennas. Run more transmissions, or on another day.
- **RBN: which frequency is A?** The two biggest frequency groups become A and B. Change them with the dropdowns.
- **Both antennas at the same time on two transmitters?** That is what [WSPRadar](https://www.wspradar.org/) by Markus (DL1MKS) is built for.

## The real examples

**Just looking? Open an example.** Click **Show me an example** on the Compare page for a list of ten real tests, each with its result. **Open** loads the full result, set up the way the test was run:

- **Vertical vs 44 ft doublet** (K5OHY, 20 December 2026): the same pair on 15m, 17m and 20m, 8 transmissions each. The doublet is a wire, so these also show the result by direction. On 20m it is too close to call overall, but each antenna was stronger in its own direction.
- **Quarter-wave vs 2 element vertical** (K5OHY, 20m, 1 November 2026): 16 transmissions with four in the middle left out. The 2 element was pointed NE, so this also shows front, sides and back.
- **40m loop vs 20m dipole** (K5OHY, 20m): 12 WSPR transmissions, and the same pair as a quick CW check on the Reverse Beacon Network, on 14069.5 and 14070.5 kHz. The dipole's wire ran NW to SE, so both also show the result by direction. The loop somewhat favors the west or south.
- **17 ft whip vs Performer** (Dale, N3HXZ, 20m): nine hours, switched every 30 minutes. The whip was on a 5:1 unun at ground level, and the Performer is a tuned elevated quarter-wave.
- **REZ (25 ft whip) vs MC-750 (17 ft whip)** (KI8R, 40m, 16 and 17 April 2026 UTC): 30 transmissions in three sessions, from a DX Engineering video. The whips are different lengths, so some of the difference may be the longer whip, not the antenna.
- **Delta loop vs vertical** (Callum, M0MCX, DX Commander, 14 January 2026): on 20m and on 40m, each antenna with its own callsign. A is the antenna that sent first, as in his log: the delta loop (M0MCX) on 20m and the vertical (M0XXT) on 40m. Each is only three pairs of transmissions, so treat them as a demonstration of what a short test can and cannot say, not a ruling on the antennas.

A result is for that day, those antennas and those paths. It is not a ranking.

## Reference: what every part of the page shows

<details>
<summary><b>Recommended WSPR setup, step by step</b></summary>

### Recommended WSPR setup

A WSPR transmission lasts about 110 seconds of each 2-minute slot, so there is a short break between transmissions. Flip the antenna switch in that break.

The numbered steps below are for the **After every transmission** option. For **In long blocks**, see *How do I run a long-block test?* below.

1. Connect the transmitter to an A/B coax switch with one antenna on each output. Use one band, one power and one callsign for the whole test. **Check what your switch does to the antenna you are not using.** Many coax switches ground it. An unused antenna that is grounded (or left open) can inadvertently interfere with the one that is transmitting, skew its radiation pattern and even act like a parasitic element, and that can skew the result. How much depends on how far apart the antennas are, their polarization and whether they are resonant on that band. Keep them as far apart as practical, and remember the page cannot see this: it only sees what the receivers heard.
2. Let the transmitter send in every slot. If it can send an extra packet between cycles (for example a 6-character locator option), turn that off.
3. Wait for the transmission to end, flip the switch, and let the next one start. Go **A, B, B, A, A, B, B, A …** (recommended: each antenna gets the same mix of earlier and later turns, so a steady change in the band cancels out) or **A, B, A, B …** (simpler, but B always goes second), always starting on A. Note the time of the first transmission.
4. Run at least 8 to 12 transmissions (4 to 6 pairs, 16 to 24 minutes); 16 to 28 is better. Eight is a first look at signal strength. It is too few to tell which antenna reached more receivers, because that needs at least 6 pairs where one antenna clearly reached more (pairs that tie don't count), so plan on 16 to 28 transmissions, or more, for small differences or a reach summary.
5. Wait about 5 minutes, pick the date, and click Load spots.
6. Under **Filters**, set **Band** to the band you tested (the page compares one band at a time). Then, in **Check how this test was set up**, set **Transmissions in your test** (every 2-minute cycle on either antenna counts: A then B is 2), and **Starting at (UTC)** if it was not the latest test. It shows how small a difference that many pairs can reliably show. Check the **Order** and the Antenna column match your notes. Fix any row, or clear it to leave it out. When it matches what you did, click **This matches what I did: show the result**.

For **After every transmission**, use an even number of transmissions: an odd one has no partner and is left out. (In long blocks nothing is paired, so this does not apply.)

</details>

<details>
<summary><b>How do I run a long-block test?</b></summary>

**Long tests.** For a long, time-averaged test (one antenna for 30 minutes or an hour, then the other, over several hours), choose **In long blocks** under *Your test*, then give the start time, minutes per block and number of blocks. Every transmission in a block counts for that block's antenna, and each receiver's reports on A and on B are compared as a whole. Aim for 20 or more reports per receiver on each antenna. Shorter blocks of 10 or 20 minutes can work as well: what matters is running enough blocks to get at least 20 reports per antenna at each of enough receivers to see the big picture, and propagation decides how long that takes. You can keep clicking **Load spots** while you collect and watch the **Data used** box (the count of receivers with 20 or more reports on each antenna) to see when enough is enough. The start time can be typed (12:30 or 1230), even if nothing was heard at that minute. The From of each block can be edited in the table (each block ends when the next one starts, so that is all you need; untick the box to set the To times yourself), and for uneven blocks you can paste a schedule, one block per line like `16:40-17:12 A`. A test that runs past midnight UTC needs **Date range** under Period, with To set to the next day; the page says so if the blocks run past the spots loaded.

</details>

<details>
<summary><b>A quick CW check with RBN</b></summary>

### With RBN

Call CQ with the first antenna on one frequency, then with the other antenna on a nearby frequency, back to back (a minute or two apart). Under **How to get them**, choose **Download a day** for a finished day (today too when live spots are available) or paste the spots from reversebeacon.net, then click **Load spots**. The two biggest frequency groups become A and B; change them with the dropdowns, then click **This matches what I did: show the result**. Skimmers report slightly different frequencies for the same signal, so the page splits spots 0.5 kHz or more apart, and looks down to 0.1 kHz if it finds one group. Use frequencies at least 0.5 kHz apart. RBN is compared by frequency only, because skimmers report a spot a minute or more after you send, which is too blurry to separate A and B by the clock.

Send plenty of CQs on each side, at the same power and speed (or enter the power under **Power**).

</details>

<details>
<summary><b>A different way to test: WSPRadar</b></summary>

### A different way to test: WSPRadar

FarField Lab compares two antennas one after the other: one transmitter, an A/B switch, and the same receivers hearing both. If you can send both antennas at the same time, on two transmitters in the same WSPR cycle, [WSPRadar](https://www.wspradar.org/) by Markus (DL1MKS) is built for that: synchronized, same-cycle benchmarking, with its own method and documentation. The two go about the same job in different ways, so use whichever suits your equipment.

</details>

<details>
<summary><b>What happens to each receiver, and why are some left out?</b></summary>

### What happens to each receiver

This section and the picture are for the **After every transmission** option. With **In long blocks** nothing is paired: each receiver's reports on A and on B over all the blocks are compared as a whole. The rules about being on the band, hearing both antennas and the slider's minimum reports still apply.

![What happens to the receivers in one pair of transmissions (After every transmission option)](../images/two-transmissions.png)

The picture follows five receivers through one A transmission and the B transmission after it. A receiver that **heard both** antennas, enough times, is **used for strength**: the difference between its two reports is what the result is built from. A receiver that heard only one side counts for **reach** (which antenna was heard by more receivers) but not for strength. A receiver that was not **on the band** (it decoded nothing on this band in your slots) is not counted at all, because a miss from a receiver that was tuned elsewhere says nothing about your antennas. And a receiver that heard both only once is dropped by the **slider** (below), because one report is too thin to trust. A real test repeats this for every pair of transmissions.

</details>

<details>
<summary><b>How long should my test be, and what does the slider do?</b></summary>

### How long should my test be, and what does the slider do?

**The slider** (both options). On the **Receiver by receiver** tab, *Only receivers with at least this many reports on each antenna* sets how many times a receiver must have heard each antenna to count. A receiver that heard you once can be swayed by one lucky report; one that heard you ten times gives a steadier answer. Raising the slider keeps fewer receivers but more trustworthy ones. It also helps with the weak-signal limit: reports near WSPR's decoding floor are never decoded for the weaker antenna, so receivers at the edge make the two antennas look closer together than they are. The switch *Use these settings for the summary and the other tabs too* sends the same setting to the summary and the other tabs. The stations it leaves out still show in the **Distance** and **Direction** tables, the **DX** table and the Quick look as *few*: a group that only they heard both antennas in gets a faint dashed bar and its figure in brackets, so nothing goes missing, but they never change the result.

**Where the slider opens.** On a short test with alternating transmissions it opens at the lowest setting where one more step moves the average gain, and the summary's pair-by-pair figure, by less than 0.25 dB, with at least 30 receivers left. If nothing settles it opens at 2. On a long-blocks test it opens at 20 reports (Dale's method), falling back to 10, 5 or 2 when too few receivers remain. The table *How the result changes as the slider rises*, in the dashboard, shows every setting for a test of up to about 40 transmissions (steps of 5 for a longer one), so you can see for yourself where it settles. The numbers can keep rising as the slider goes up: the receivers dropped first are the weak, far ones, where reports near WSPR's floor are partly missing, which squeezes the gap toward zero.

**The summary and the slider.** For WSPR tests the summary uses the receivers the slider keeps, so the headline and the dashboard count the same receivers. Turn off *Use these settings for the summary and the other tabs too* to make the summary count every receiver that heard both antennas. Either way a line under the summary gives the other number, and *Numbers at a glance* gives both with the reason they differ: the extra receivers had fewer reports than the slider asks for (2 on the short example, 40 on the long one), so they swing more. RBN tests keep counting every skimmer.

**Has it settled?** Raise the slider one step at a time and watch the average, biggest and smallest gain at the top of the tab. When they stop moving, the result has settled (it has *converged*) and you can trust it more. If they keep moving, the test is too short or too few receivers heard it. Keep at least 5 to 10 receivers: with fewer, a handful of stations decide the answer, and it can look settled only because almost nothing is left. The **Data used** box on the Result tab shows how many receivers each setting leaves.

A long test behaves differently. Because it runs for hours, the band can open or close to different parts of the world during it, so the average gain may keep moving even when you have plenty of reports. If the line has not flattened, look at **One receiver over time** (on the Receiver by receiver tab) before deciding you need more data. Dale finds long tests are usually settled between 20 and 40 reports per antenna at each receiver.

**Looking at part of a long test.** You can analyze any slice of a long test to see how a time of day behaves. In *How this test was set up*, set *First block starts at* to a time when antenna A went on, and *Number of blocks* to the length you want: with 30 minute blocks, 6 blocks is a 3 hour slice. Start each slice where your A, B pattern starts over (any time A goes on for A, B, A, B; every fourth block for A, B, B, A), and use whole A-and-B pairs. A smaller slice has fewer reports per receiver, so lower the slider to match.

**How many transmissions?** This section is for the **After every transmission** option. For **In long blocks**, aim for 20 or more reports per receiver on each antenna (see *Long tests* above). Dale, N3HXZ, ran the same pair of antennas as 16, 12 and 8 transmissions. In his tests:

- Shortening the test changed the average gain much more than the slider did: the shorter the run, the lower and less steady the gain.
- For a small difference of 2 to 3 dB, plan on 16 transmissions or more. Dale has never got a relative gain more accurate than about 1 dB either way, so a difference that small is hard to pin down.
- Keep the slider at or below about half of each antenna's transmissions. With 4 transmissions per antenna, a slider of 4 asks for a receiver that heard every one of them, and none did.
- If the average keeps climbing as you raise the slider and the receivers drop away, it has not settled. More transmissions help more than a higher slider.

**Every transmission, or long blocks?** Switching after every transmission shows one stretch of time; long blocks average over changes in the band, so the two can give different numbers on the same station. In another of Dale's tests, shortening the blocks moved the block result toward the every-transmission one. When the band is changing, which one you run, and when, can matter as much as the antennas. A block can be as short as 2 minutes, which is one transmission: that runs the long block averaging on a test that switched after every transmission, so the two methods can be compared on the same data.

</details>

<details>
<summary><b>What does each results tab show?</b></summary>

### Reading the result

- **The PDF report.** On the **Result** tab, *Download report (PDF)* gives a short report, one idea per page:
  1. **The answer:** the Quick look.
  2. **Where each antenna was stronger:** the map and the compass rose, with the direction rows.
  3. **Who heard you:** heard both or only one, a map and lists of the one-antenna stations, and DX by continent.
  4. **Station by station:** every station that heard both, and the result by distance.
  5. **The test, over time:** what was sent in order, the timeline, and round by round.
  6. **Details:** the full summary in words, the test setup (so someone can repeat it) and the data used.

  The full tables can be downloaded as CSV on their tabs.
- **Result.** The tab under the summary: a scoreboard, who heard you on each side, and a timeline of every spot in the order it happened. **Download report (PDF)** is at the top of this tab, and a collapsed **Numbers at a glance** box lists the different gain figures side by side with how each is worked out. A collapsed **Data used** box says how many spots and receivers went in (loaded, in the test, compared, and how many have 5, 20 and 40 or more reports on each antenna) and what was left out and why; it is in the PDF too.
- **Direction & distance.** A world map centred on your station (distance from the centre is true distance, angle is true compass bearing), coloured by direction and distance: which antenna is stronger, or the SNR with A or B, or just the receivers (filled where both antennas were heard, open where only one was), so you can see whether an antenna is getting out toward Europe, Asia or Oceania; zoom between nearby, half the world and the whole world. Then a rose chart of how much stronger one side is toward each direction (longer bar means a bigger difference; blue A, orange B; fainter or hatched for fewer receivers; pick 45, 30 or 15 degree sectors, or one direction to see its numbers), the average SNR by direction, and the same by distance range.
- **Receiver by receiver.** Every station that heard both sides, as a chart and a table. The table gives each station's **relative gain** (B's SNR minus A's, so A is the reference and B the test), and two charts plot that gain against direction and against distance. The table also gives each station's own **95% range** (Welch, from its dB reports; needs 3 or more on each antenna) and **Clear?**: B ✓ or A ✓ when the whole range is on one side of 0, *not clear* when it crosses 0. A **By direction** section starts with a round chart: each station at its direction from you, farther out the farther away it is, coloured by B minus A (faint when its range crosses 0), and two boxes naming the direction where each antenna gained most (only directions with at least 4 stations and a range clear of 0 count). Below it, a chart gives each station its own row, grouped by direction (N, NE, ... NW), with a dot for its gain and a bar for its 95% range, and a map shows the same stations coloured the same way. A beam's pattern shows as colour in front and grey or the other colour behind. Click a station's row or its dot on the map to show it in **One receiver over time**; point at a dot on the map for its numbers. You choose how each station's reports are averaged (SNR in dB, or linear power) and the minimum number of reports a station needs on each antenna, so you can watch the answer settle as the weak, thin stations drop out. Pick one station (sorted A to Z, by distance, by direction or by reports) to see every report from it against time for both antennas, with each antenna's average, the relative gain and its 95% range, which shows fading and band changes at a glance. Under the relative gain charts, a **summary table** gives the average gain by direction (eight octants or four quadrants) and by distance (Short, Medium and Long, with cut points you can change), with the number of receivers, a 95% range and a verdict for each (B better, A better, can't tell, or too few to call); it is in the PDF too. For a long-block test, a **Relative gain over time** view averages the gain in windows that are a few block lengths long (20 minutes with 10 minute blocks, 40 with 20 minute blocks) (all stations, with a 95% range, plus the picked station), so a band opening during the test shows up instead of being averaged away. The difference cancels each station's own noise level, so stations can be compared with each other.
- **Linear average.** The standard SNR average next to the same comparison done by averaging power instead of dB (each report turned into power, averaged per antenna, turned back into dB), overall and by direction, with when to use which.
- **Maps.** A's map and B's map side by side.

Differences are always shown as who is ahead and by how much (for example *B +2.0 dB*), never as a negative number.

</details>

<details>
<summary><b>Heard only one antenna, DX, and directional antennas</b></summary>

### Heard only one antenna

The dB figures need a station that heard **both** antennas. On the **Result** tab: the farthest one-antenna station for each side, and a map of where they all were. The full lists (farthest first, with distance, direction and continent) are folded under **Every station that heard only one**. They are often the DX.

### DX

**DX** = a station on another continent than your callsign's. The **DX by continent** table (folded, on the **Result** tab) gives, for each continent:

- how many stations heard A and B, and how many heard only one;
- who was louder at the ones that heard both: ✓ = sure, grey = not sure.

*DX stations* in the Quick look gets a ✔ only when the one-antenna DX stations split clearly enough not to be chance.

### Directional antennas

Set it in **Check how this test was set up** → **Directional antenna (optional)**, before you show the result: which side (A or B), the kind, then tap the way it runs or points (N–S, NE–SW… for a wire; N, NE, E… for a beam). A map from your station shows it: broadside or front shaded in the antenna's colour, the ends or back in grey. **Fine-tune (°)** sets any other direction. The setting is kept in the page link.

| Kind | Direction | Groups |
|---|---|---|
| Wire dipole or doublet | The way the wire runs (SE–NW = 135 or 315) | **Broadside** (within 30° of broadside), **In between** (30°–60°), **Off the ends** (within 30° of the wire) |
| Beam | Where it points | **Front** (within 45°), **Sides** (45°–135°), **Back** (beyond 135°) |

The groups are in the **Quick look** card. Each shows who was louder there, from the stations that heard both: ✓ = sure, grey = not sure. A wire is usually best broadside and a vertical off the ends, so the overall figure can look close even when each wins its own directions.

**Why a direction can be not sure**, even with many stations:

- Fading on your end moves every station up or down together, once per transmission. More stations do not average that out. More A/B pairs do.
- So each direction's range is widened by how much its own pairs disagree, the same way as **Overall**.
- *Example.* 20m doublet test, *In between*, 29 stations: the four pairs gave the doublet +3.7, +0.7, -0.4 and +2.3 dB. Average +1.5 dB, range -1.4 to +4.3 → not sure.
- To settle it: a longer test (16–28 transmissions), and again on another day.
- Several directions are checked at once, so now and then one gets a ✓ by luck. Trust a ✓ more when it fits how the antenna should work, or when it comes back in a second test.

</details>

### How the comparison works

This section is the short version. The [technical methodology](METHODOLOGY.md) lists every rule and number, how the program was checked (including tests where A and B are the same antenna), and what it does not establish.

<details>
<summary><b>How does the comparison work, step by step?</b></summary>

The idea is simple: ask the same receivers about both antennas, so everything that stays the same for both antennas drops out. A receiver in Germany has its own noise level and its own path to you, and those stable effects are the same for A and B. Conditions that change over time are not the same, which is why the antennas are alternated and why a result is worth repeating on another day. Subtract the receiver's report for A from its report for B and what is left is the difference between the antennas at that receiver. That is the **relative gain** (B minus A, in dB, so A is the reference and B the test; the program works with A minus B internally and shows who is ahead and by how much). Do it for every receiver that heard both and average the results, and you have one number for how much better or worse B is than A, with a 95% range showing how uncertain that number is. WSPR reports move dB for dB with your power as a good approximation, so a difference in transmit power is simply added or subtracted first.

Only receivers that heard both antennas count, only receivers that were on the band during both antennas' transmissions (they decoded other stations in those slots), and every receiver counts on its own, even when several are at one place. The long-test method (relative gain at each receiver, linear-power averaging and long alternating blocks) comes from the work of [Dale, N3HXZ](https://www.n3hxz.net/), who compares antennas this way with WSPR. The quick paired test is this app's own.

The one real choice is how to combine a receiver's several reports on the same antenna. There are two ways:

- **dB, the default for quick tests.** Switch after every transmission. Each A transmission is paired with the B transmission next to it, a minute or two apart, and the dB difference is taken for each pair. A receiver's answer is the middle value of its differences. Because A and B are measured minutes apart, slow changes in the band mostly cancel, and a receiver that heard only a few pairs still counts. This is the right choice for a quick test of 8 to 16 transmissions.
- **Linear power, for long tests.** Run each antenna for a block of 30 minutes to an hour, alternating over several hours. Each report is turned from dB into a power ratio (10 to the power of dB divided by 10), all of a receiver's reports on A are averaged as power, the same for B, and the ratio of the two averages is turned back into dB. This is the arithmetic mean of the decoded signal-to-noise power ratios (it is not received power in watts), and it does not depend on any two particular transmissions matching. It needs many reports per receiver: this app aims for 20 or more on each antenna, and the published method keeps receivers with 40 or more. Alternating blocks help balance band changes (an opening, a fade) between the two antennas, but they can't guarantee it.

Why they can disagree: averaging in dB treats every report as equal (and the app uses the middle value of the dB reports), while averaging power lets the strong reports count for more. For example, reports of 0, 0, 0 and 20 dB have a middle value of 0 dB and a plain dB average of 5 dB, but as power they average to about 14 dB, because the one 20 dB report carries 100 times the power of each of the others. Neither is wrong: they answer different questions, the typical difference versus the difference in average power. More reports generally make the averages steadier, especially when both antennas are tested repeatedly under comparable conditions. Twenty to forty reports per antenna at each receiver is a useful target, but no fixed number guarantees a reliable result.

**A limit on weak signals.** WSPR decodes down to about -28 dB under good conditions. A signal weaker than that is never reported at all, so an average of the reports you do have is not an average of everything that was sent. The app can ignore reports near that floor as a check on how much they matter, but that does not correct for the missing ones. Compare how many receivers heard each antenna as well as how strong they were, especially when one antenna is much weaker.

On the **Linear average** tab, and in the table on **Receiver by receiver**, you can see both answers side by side and change the minimum number of reports a receiver needs. In a long-block test the minimum starts at 20 reports. Under *Leave out some reports or receivers* you can also ignore reports at or below -27 dB (the edge of what WSPR decodes) and leave out receivers closer than a distance you choose, such as ones that could hear you by ground wave; both change the averages on those two tabs, and the summary too while *Use these settings for the summary and the other tabs too* is on (it is on by default for WSPR). A third setting drops a whole station when more than a share you choose of its reports are at the floor, for stations that only hear you at the edge. When at least 3 receivers hear one antenna 20 dB or more stronger than the other (those are the likeliest to have reports at the floor), the page says so and offers that setting at 20% with one click, if it would drop any of them; the Dale N3HXZ suggestion is to start there. If the two agree within 1 dB, that is a useful consistency check, but not independent proof, because both use the same reports. If they disagree substantially, find out why before drawing a conclusion. For a short alternating test the paired dB method is generally preferable. For a longer, well-balanced test the linear-power method is another useful measure, though a few very strong reports can dominate it. Collect more data before believing a small difference. To check that the relative gain has settled, raise the minimum reports a step at a time and watch the biggest and smallest gain: when they stop moving, the result has converged. Keep at least 5 to 10 receivers, because with fewer a handful of stations decide the answer. About 5 or more reports on each antenna is typical, but how many it takes depends on the test (in Dale's studies, a long-block test needed roughly 20 per antenna to get within about 1 dB), so look at the numbers at several settings instead of trusting one.

#### The math, step by step

For each receiver we work out one number: how many dB better (or worse) antenna B did than antenna A at that receiver. We call it **G**, for gain. Then we combine the G values from all the receivers. If B was sent at a different power, its readings are first shifted by that many dB so the antennas are compared at equal power. G measures real-world performance along those paths, not absolute antenna gain. (Inside the program the subtraction is done the other way round, A minus B, and shown as who is ahead and by how much.)

A few words used below. A *reading* is one SNR report in dB. The *middle value* (the median) is what you get when you line the numbers up and pick the one in the middle, so one wild reading can't move it.

**Method 1: the dB way (quick tests)**

1. For each A, B pair of transmissions, subtract A's reading from B's.
2. Line up those differences and take the middle value. That is G.

*Example.* A receiver's five pairs give +4, +6, +5, +20 and +5 dB. Lined up they are 4, 5, 5, 6, 20, so the middle is **+5 dB**. The odd +20 doesn't distort the answer. For long blocks with no pairs, the middle of all B's readings minus the middle of all A's is used instead.

**Method 2: the power way (long tests)**

1. Turn each reading from dB into a power number: 0 dB is 1, 10 dB is 10, 20 dB is 100, and -10 dB is 0.1. (The rule is 10 to the power of dB divided by 10.)
2. Average A's power numbers, and average B's power numbers.
3. Divide B's average by A's average.
4. Turn the answer back into dB. That is G.

*Example.* A's readings are 0, 0, 0 and 20 dB, which are powers 1, 1, 1 and 100, averaging 25.75. B's are 5, 5, 5 and 5 dB, each 3.16, so B averages 3.16. Dividing gives 0.123, which is **-9.1 dB**. A's one loud report dominates, which is why this method needs many reports from each receiver. Even with many reports, it only averages successful decodes: signals too weak to decode are missing from the data (see the note on weak signals above).

**Combining the receivers**

1. Count every receiver on its own, including several at one place.
2. Add up the G values and divide by how many there are.

*Example.* Four receivers give +5, +3, +6 and +2 dB. The total is 16, and 16 divided by 4 is **+4 dB**, so B is about 4 dB better.

**How sure is that number?** The app also gives a 95% range. Suppose B comes out +4 dB stronger with a range of +3 to +5 dB: the whole range is above zero, which is good evidence that B is stronger. If the range ran from -1 to +9 dB, there is too much uncertainty to call a winner. (Strictly, a 95% range means that if you repeated the test many times, about 95 of every 100 ranges built this way would contain the true value, provided the method's assumptions hold.) A side is declared ahead only when the whole range is on its side of zero and the gap is at least 1 dB. A smaller gap is called no meaningful difference, which covers two cases: the whole range sits inside 1 dB, or a lead is probably real but under 1 dB. Neither proves the antennas are identical, and a short test can still be fooled by changing propagation.

</details>

<details>
<summary><b>For the math-minded: the formulas</b></summary>

**Symbols.** For one receiver, $a_1 \dots a_m$ are its readings on antenna A and $b_1 \dots b_n$ its readings on antenna B, all in dB. $G$ is the relative gain, B minus A. $N$ is the number of receivers, and $\Sigma$ means "add up".

**dB method (quick tests).** Each B transmission is paired with the A transmission next to it, round $k$, and the receiver's answer is the middle value of those pair differences:

$$G = \mathrm{median}_k \left( b_k - a_k \right)$$

When blocks are long and there are no pairs, the same idea is used on the whole set: $G = \mathrm{median}(b) - \mathrm{median}(a)$.

**Linear power method (long tests).** Each report is turned into a power ratio, a power average is taken for each antenna, and the ratio is turned back into dB:

$$G = 10 \log_{10} \frac{\frac{1}{n} \sum_{j=1}^{n} 10^{b_j/10}}{\frac{1}{m} \sum_{i=1}^{m} 10^{a_i/10}}$$

Because WSPR reports move dB for dB with transmit power, $G$ is the relative signal-strength advantage of antenna B over A at that receiver, however strong or weak that receiver is.

**Combining receivers.** Every receiver counts on its own, leaving $N$ receivers with gains $G_1 \dots G_N$. The headline number is their mean, each receiver counting equally:

$$\bar{G} = \frac{1}{N} \sum_{r=1}^{N} G_r$$

This gives equal weight to each receiver callsign, not to each place. Receivers at one site share a path and a noise level, so they are not fully independent, and where several share a site the stated range can be narrower than the real uncertainty.

**The 95% range** says how uncertain that average is, and the app uses a few methods depending on the test. For the standard comparison it resamples the receivers (a bootstrap). For an alternating test it also widens that range when needed to allow for fading from one pair of transmissions to the next, which moves every receiver together. Each direction and the DX row get their range the same way, from their own receivers and pairs. For short unpaired tests and for the linear-power check it uses the Student t interval, $\bar{G} \pm t_{0.975,N-1} s/\sqrt{N}$, where $s$ is the standard deviation of the $G_r$ and $t$ is the Student t critical value for $N-1$ degrees of freedom. A range is not a guarantee that the true difference lies inside it.

</details>

<details>
<summary><b>Why do the gain figures differ?</b></summary>

### Which number is which

One test gives several figures that all answer "how much stronger is B?". They are different ways of averaging the same receivers. Signal advantage, Average gain and Typical gain usually land within a few tenths of a dB of each other, more when a few receivers gain far more than the rest. The Power average can sit a dB or more away, because strong reports count for more in power. The **Numbers at a glance** box on the Result tab shows all of them for your test.

| Figure | Where | What it is |
|---|---|---|
| **Signal advantage** | The summary, and a tile on the Receiver by receiver dashboard | The summary's number. For a test that alternates, taken pair by pair: at each receiver only an A transmission and the B one right after it count. The number to quote. |
| **Average gain** | Dashboard, Receiver by receiver tab | Each receiver's middle report on A minus on B over the whole test, including rounds where only one side was heard. It follows that tab's settings, and is Dale's method for long tests. |
| **Typical gain** | Dashboard | The middle receiver, so a few extreme receivers do not pull it. |
| **Power average** | Linear average tab | Each receiver's average power instead of its middle dB report, a cross-check. |

In a long-blocks test there are no pairs, so the Signal advantage and the Average gain are worked out the same way: each receiver's average power on A against B, as in Dale's method.

</details>

### How the summary is decided

<details>
<summary><b>How is the summary decided?</b></summary>

- **Strength.** Only stations that heard both sides count, so each station is its own control. It needs at least 5 stations that heard both sides. Each station's difference is averaged, with a 95% range. A side wins if the whole range favours it and the gap is at least 1 dB. A smaller gap is called *no meaningful difference*, meaning either that the range sits inside 1 dB or that a lead is real but too small to matter; it does not prove the antennas are identical.
- **Reach.** How many different stations heard each side. For WSPR it is judged one pair of transmissions at a time, because fading on your end moves every receiver together. It needs at least 6 decisive pairs, ones where one antenna reached more stations (ties don't count), so a short test often can't call it. For RBN and long-block tests, which have no pairs, reach is judged on the stations that heard only one side, and needs at least 4 of them.
- **Too close to call** means the data aren't strong enough to separate the antennas. One may look ahead, but ordinary variation could explain the gap, and the summary says how often a lead that size, in that direction, would still appear if the two truly reached equally (for example about 12% of the time). That is not the same as the antennas being equal, and it is not the probability that one is better. For RBN it also says how much more data would settle it.
- **Direction and distance** are only called when at least 4 stations heard both sides there, the gap is at least 2 dB, a stricter 99% range agrees, and the range shown for those stations is clear of zero. With this many sectors checked at once, treat a direction result as a lead to follow up, not a finding.
- **Two ways of averaging.** The dB average and the linear (power) average are explained under *How the comparison works*, above. The **Linear average** tab shows both so you can check that they agree.
- **Fairness.** For WSPR only receivers that were on the band during both sides' transmissions count, and cycles heard by 2 or fewer receivers, or by under 5% of the usual number, are ignored when normal cycles are heard by many more (usually a few receivers with a wrong clock, which also happens in a slot where you skipped a transmission). A cycle with no partner on the other antenna is left out. If no A and B transmissions are within 10 minutes of each other, the test still runs, comparing all of each receiver's A and B reports, with a warning that the band may have changed in between. Power differences are corrected (WSPR carries the power). Every skimmer counts on its own, even several at one place. They see the same sky, so a place with many receivers weighs more in the average. If A and B were sent more than about 10 minutes apart, the summary warns that the time of day could explain the difference.

</details>
