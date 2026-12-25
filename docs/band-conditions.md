# Band conditions

<!-- help:replaces-page-guide -->

## What this page answers

**Which bands are open near me right now, and where would my signal be heard?**

It takes the WSPR stations transmitting near you in the last half hour and restates what receivers reported for your power and mode.

## Before you begin

- **A place:** your callsign, a grid square (the one you are operating from, if you are portable), or **My location**.
- **Your power and your mode:** CW, SSB, FT8 or WSPR.
- **You do not need a WSPR transmitter** and there is nothing to upload. By default the page uses other people's WSPR transmissions near you.
- **If you have a WSPR transmitter, you can point the page at it** instead (**Learn from → One transmitter**). The answer then comes from your own antenna and location, which is the closest match to how you will be heard.

## Get your first result

1. Open **Band conditions**.
2. In the sidebar, under **Where**, choose **Find me by**. Either type your **Callsign** (and **Grid square (optional)** if you are portable), or choose **My location** and allow your browser to share it. Your position is not saved; only a box around it goes to wspr.live.
3. Under **Your station**, at the top of the page, set **Power (watts)** (it opens at 100) and **Mode**.
4. Read the top card and the band tiles.
5. Under **Look closer at a band**, pick a band. It is outlined in the tiles, and the map shows only that band.

**To use your own WSPR transmitter:** under **Learn from**, choose **One transmitter**, and check **Transmitter callsign** (it starts as yours; it is the callsign your transmitter sends in WSPR). A transmitter sends each band only now and then, so set **Look back** to **1 h** or **2 h** to give it more to go on.

## Read the result

- **The top card** says what the figures are for (your power, mode and grid), how many WSPR spots and stations are behind them, and how far to trust DX: **DX coverage: very thin**, **DX coverage: thin in each region**, or **DX coverage: good**. It is about how many receivers are listening far away, not whether DX is easy.
- **A tile for each band** shows:
  - its status: **Open**, **Marginal**, **Local only** (the only receivers hearing you are close by, so nothing has skipped yet), **Quiet** or **Too few receivers** (only 1 receiver heard the stations near you on that band), with an arrow when it is rising or fading;
  - how far away the best receiver was;
  - a few small bars for how its strength moved over the look-back;
  - how much data is behind it: **High**, **Moderate** or **Low** confidence.
- **The region grid** shows, for each band and region (US East, Europe, South America and so on), the chance a receiver there would hear you. A cell with only 1 or 2 receivers shows just the count, because one lucky receiver proves little. A DX cell can also carry an **RBN clue**, such as 📡 3/9: 3 of the 9 US stations within 600 miles of you calling CQ on that band in the last hour were spotted by RBN skimmers there (it shows when 20% or more were; hover over it to see who). It often shows where WSPR is blank, such as Japan, and in a 55-day check it meant a real path about half the time. It needs other CW stations near you calling CQ, so a quiet band has none. A DX cell that WSPR alone would make green or amber, with no 📡 behind it, shows **hint** instead of a percentage (hover over it for the WSPR figure): checked against eight CW POTA stations in November 2026, six of them not used to set any of this, such boxes came good only about 1 time in 4, against about 3 in 4 with a 📡. A hint is still worth a quick CQ. When the RBN data cannot be had, the DX cells show WSPR alone.
- **Sun · last 7 days**, under the sun readings: one line with the week's storm, solar flux and strongest flare. Open it for the chart.
- **Worst storms of this cycle**, under it: pick one of the big storms since December 2019 to see its week.
- **The map** shows the receivers that would hear you. Switch on **Day and night line** to see where the low bands tend to do best.
- **The tabs at the bottom:** **Band by band**, **Margin and power needed**, **Sun and MUF**, **Farthest receivers** and **How this works**.

## Look deeper

- **Learn from:** **Stations near me**, or **One transmitter**: your own WSPR transmitter, or a friend's, treated as you (the page says "…'s own antenna and location stand in for yours"). It only shows what that one station was doing.
- **Area around you:** how far from you a WSPR station counts as near. If fewer than 3 stations transmit nearby, the page widens it and says so. The DX regions (Europe, Africa, Asia, Oceania, South America, Mexico and the Caribbean) always look at least 600 miles out, because few stations near you reach that far; the US and Canada, and the band tiles, use your area.
- **Look back:** **30 min**, **1 h** or **2 h**. A shorter look-back follows a band that is opening or fading more closely.
- **Antenna vs theirs (dB)** (under **Your station**: your antenna compared with the WSPR stations' near you) and **Safety margin (dB)** (in the sidebar; it opens at 3).
- **Refresh** (beside the spots line) and **Refresh now** (in the sidebar) ask wspr.live for the latest spots.
- **Sun and MUF tab:** the space weather from NOAA and the MUF near you.

## What it cannot tell you

It is an estimate from other people's signals near you, not a measurement of yours, and it is good to a few dB at best. A band with no reports is not necessarily closed. The percentages are not measured success rates: they run high for being spotted by an RBN skimmer. Reports arrive a few minutes late.

## Common questions

- **"Enter your callsign or a grid square in the sidebar, or choose My location."** That is the empty page. Use **Use my location** or type one of them.
- **"Only a few WSPR stations transmit near you, so I widened the area."** The page needed at least 3 stations, so it looked further out.
- **"No WSPR station … was heard in the last 30 minutes."** Widen the area, look back further, or try again in a few minutes.
- **My browser asks for my location after every refresh.** Choose *Allow* in the browser's site settings, not *Allow this time*.
- **"… had no WSPR spots in the last 30 minutes."** (one transmitter) Check the callsign, or look back further.
- **A band is marked Local only.** Only nearby receivers heard it, so it may not be open for DX yet.

## Reference: what every part of the page shows

<details>
<summary><b>What is every part of the Band conditions page, and how far can I trust it?</b></summary>

### What the page does and where its data comes from

The **Band conditions** page (in the sidebar menu) tells you which bands are open and where a signal like yours would be heard, which helps when you are deciding whether to change band at a park. It takes the WSPR stations transmitting near you (your grid square or callsign, within an area you choose) over the last half hour (or the last hour or two, your choice; a shorter look-back follows a band that is opening or fading more closely), and restates each report for **your power and mode**: SNR moves dB for dB with power, and each mode needs a minimum SNR, so the gap is your margin. The page's link remembers your choices, including that you used **My location** (never the position itself), so a browser refresh or a bookmark opens where you left off and asks the browser for your location again; choosing *Allow* in the browser's site settings, not *Allow this time*, stops it asking. The **Refresh** button beside the spots line, and *Refresh now* in the sidebar, ask wspr.live for the latest spots without reloading the page.

### Look closer at a band

Under the band tiles, pick a band. It is outlined in the tiles and the table, the map shows only that band, and a short summary of it (how many receivers heard it, the farthest good one, the best and hardest regions) appears beside the map. Pick another band to switch to it, or click the chosen band again to see every band.

### The dashboard

The page is a dashboard you can read at a glance. A tile for each band shows its status (an arrow means it is rising or fading; **Local only** means the only receivers hearing you are close by, where the ionosphere is not needed, so nothing has skipped yet), how far away the best receiver was, a few small bars for how its signal strength moved over the look-back, and how much data is behind it. A strip below shows the sun and the MUF, each as a number and a one-word reading; the MUF is a model estimate and does not limit what WSPR shows is working. Then comes the region by band grid (cells with only 1 or 2 receivers show the count, not a percentage; a 📡 mark in a DX cell is an RBN clue, from how many stations near you calling CQ were spotted there, and a DX cell with WSPR alone shows hint instead of a percentage), a few short highlights, and a map of the receivers that would hear you, with its controls beside it, where you can pick a band to show only that band and switch on a day and night line (the gray line, where the low bands tend to do best). The detailed tables, the full space weather and MUF explanations, the farthest receivers and how far to trust it all are in tabs at the bottom.

### The top card and the tiles

The card at the top says what the figures are for (your power, mode and grid), how many WSPR spots and stations are behind them, and how far to trust DX: **DX coverage: very thin** (fewer than 5 receivers outside the US and Canada), **DX coverage: thin in each region** (reports from afar, but no one region has enough receivers for a solid reading), or **DX coverage: good** (at least one region has enough). In each band's tile, the status is **Open**, **Marginal**, **Local only**, **Quiet** or **Too few receivers**, with an arrow when it is rising or fading, and the confidence is **High** (15 or more receivers), **Moderate** (6 or more) or **Low**.

### The sidebar, top to bottom

- **Where:** **Find me by** a callsign (with an optional grid square) or **My location**. With **My location** your browser asks before sharing; the position is used only to find WSPR stations near you and is not saved, and only a box around it goes to wspr.live.
- **Area around you:** how far from you a WSPR station counts as near (60 to 930 miles, or 100 to 1,500 km; it opens at 300 miles or 500 km). If fewer than 3 stations transmit nearby, the page widens it and says so. The DX regions (Europe, Africa, Asia, Oceania, South America, Mexico and the Caribbean) always look at least 600 miles out, because few stations near you reach that far; the US and Canada, and the band tiles, use your area.
- **Your station** (at the top of the page): **Power (watts)**, **Mode** and **Antenna vs theirs (dB)** (your antenna compared with the WSPR stations' near you; 0 means about as good).
- **Fine-tuning** (in the sidebar): **Safety margin (dB)** (it opens at 3) and **Look back** (30 minutes, 1 hour or 2 hours).
- **The tabs at the bottom:** **Band by band**, **Margin and power needed**, **Sun and MUF**, **Farthest receivers** and **How this works**.

### Space weather

In the **Sun and MUF** tab, a **Space weather right now** card shows the sun and Earth's magnetic field right now from NOAA's Space Weather Prediction Center (solar flux and whether it has been rising or falling, the sunspot number, the Kp and A indexes, the X-ray flare level, the solar wind speed and its magnetic field direction, Bz), with a few plain sentences on what they mean for HF. The numbers are worldwide, not your path. The WSPR figures below show recently reported paths involving stations near you (a band with few reports is not necessarily closed); the card explains the why and warns of change. Solar flux is a daily noon reading, the sunspot number and A index are daily values, and Kp covers a 3-hour period. It updates every 15 minutes and disappears if NOAA cannot be reached.

**Sun · last 7 days** sits under the row of sun readings, closed to one line: the week's strongest geomagnetic storm (or the highest Kp), the solar flux on the first and last day, and the M and X flares. Open it for a chart of Kp every 3 hours, the daily solar flux and the flares, and a line on each storm with what NASA links it to (a solar eruption, a fast solar wind stream, or no cause listed yet). It covers today and the six days before, in UTC, and is not a forecast. Kp and flux come from GFZ Potsdam, flares from NOAA, and the causes from NASA's DONKI. Its latest Kp can differ a little from NOAA's in the row above. When NASA links a storm to eruptions, a **CMEs** row shows each one leaving the Sun (a diamond) and an arrow to when it hit Earth (the dashed line through the chart); hover over it for the times and the speed. It disappears if the Kp cannot be read.

**Worst storms of this cycle**, folded under it, lists the storms that reached G4 (Kp 8) or worse since this solar cycle began in December 2019, the strongest first. Pick one to see the same chart for its week. These are saved with the app, so they open at once; a new one is added by hand, and shows in the last 7 days meanwhile.

### MUF near you

In the same tab, once your location is known, a **MUF near you** card shows the maximum usable frequency (MUF) for 500, 1,000, 2,000 and 3,000 km paths and foF2, the ceiling for local NVIS contacts, with the highest band under each and a plain reading. It comes from ionosondes, which are small ionospheric radars, collected by GIRO and republished by Andrew KC2G at prop.kc2g.com. Only a few dozen report at any moment (about a dozen are working at the moment), so the card is an estimate from the nearest working sounders and says how far away they are and how old the readings are. Checked against each other, the nearest working sounder predicted another one's MUF to within about 1.3 MHz (median) and foF2 to within 0.2 MHz when they were within 2,000 km, but a place near the equator, or with no sounder within 3,500 km, is not covered. The 500 to 2,000 km figures are scaled from the measured 3,000 km MUF by the geometry of the hop, so they are rougher still. The card disappears if the feed cannot be reached.

### What the options and tables hold

- **Learn from** stations near you, or from **one transmitter**: your own WSPR transmitter, or a friend's. A transmitter at your own location with your own antenna is the closest match to how you will be heard (on 16 Oct every one of K5OHY's 72 contacts fell in a band and region it rated 80% or better, against a median of 61% using nearby stations), though it only shows what that one station was doing. That was a first check on one station on one day, not a calibration.
- A band-by-band table: open, marginal or quiet, whether it is opening or fading, how many receivers would hear you, and the farthest one.
- A region table (US East, Europe, South America and so on) showing the **chance a receiver there hears you** (with how many receivers it rests on), your margin, or the **power you would need** to reach a typical receiver there. The chance allows for the typical error of about 8 dB measured against RBN readings, and a region heard by only one or two receivers is shown greyed as a hint, since in a week of checking, regions like that were really spotted only about 4 times in 10. The **power you would need** view works the same way: it shows how many receivers each figure rests on and greys the ones resting on only one or two, which can look far too easy or too hard. The power box starts at 100 W CW.
- The farthest receivers that would hear you, and a map of them.

### About the percentages

They are estimates worked out from WSPR reports, your power, the mode thresholds and an assumed error of about 8 dB. They are good for comparing bands and directions, but they are not measured success rates: what you actually hear also depends on your antenna, the receiver's noise and the conditions. They run high for being spotted by an RBN skimmer. Checked against a week (13 to 19 Oct 2026) of four stations' CW activations on RBN (1,436 matches between an RBN skimmer's reading and a WSPR receiver's figure in all), with the local WSPR stations as the data and 100 W assumed because the real powers were not known, the predicted signal strength lined up reasonably well and more margin meant more skimmers spotting them:

| Station | Matches with a WSPR receiver | RBN reading above the WSPR-based figure | Spread |
| --- | --- | --- | --- |
| Station 1 | 749 | +9.0 dB | 7.7 dB |
| Station 2 (20m only) | 106 | +7.0 dB | 6.7 dB |
| Station 3 | 255 | +5.0 dB | 8.6 dB |
| Station 4 | 326 | +2.5 dB | 7.5 dB |

The differences between stations (power, antenna, local noise) are smaller than the spread within each. But of the skimmers the figures said could hear a station, only about 1 in 10 spotted it below the usual RBN spotting level (about 2 dB above the CW figure), 4 in 10 at a margin of 0 to 5 dB over it, 5 in 10 at 5 to 10 dB and about 7 in 10 at 15 dB or more (from the station with the most data), because skimmers are not all listening and the station was not calling CQ the whole time. 30m was the least consistent band, and DX beyond 3,000 miles had too few matches to check. A band marked **opening** is usually a little stronger now than the figures show, since they average the look-back.

### How far to trust it, and the modes

It is a guide good to a few dB, not a promise: it only counts receivers that heard the nearby WSPR stations (so with more power than they used you would be heard in more places), WSPR receivers are often quiet sites, and the mode thresholds are approximate. There is a box for how your antenna compares with theirs. The modes are CW, SSB, FT8 and WSPR, each with the SNR it needs. **CW** is the strength a hunter needs to copy you. Being spotted by an RBN skimmer, which is what gets you onto the spotting sites, takes about 2 dB more, because it also needs a skimmer that is listening and you calling CQ. That gap was measured from real CW activations (first two stations, then a week of four stations, see the table above), so it is a guide from a small sample: keep a margin if you want to be spotted. Find yourself by callsign, by grid square (the one you are operating from, if you are portable), or with a **Use my location** button that asks your browser for your position; the area around you can be set in miles or kilometres.

</details>
