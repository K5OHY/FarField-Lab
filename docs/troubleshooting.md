# Troubleshooting

| What you see | What to do |
| --- | --- |
| "RBN has no data file for ... yet" | RBN publishes a day's file after the UTC day ends. Pick an earlier date, or paste today's spots. |
| "RBN has no spots of ... for that date" | Check the callsign or try another day. |
| "Couldn't read any spot rows" | Copy the rows straight from the RBN spot table. The message quotes the first line it couldn't read. |
| "Couldn't find a location for ..." | Enter your grid square in the sidebar. |
| "No location for ..." under the stats | Those skimmers are in neither RBN's node list nor HamQTH's copy of it, so they are counted but not drawn. |
| Compare found only one frequency group | Your spots are on one frequency. The page splits spots 0.5 kHz or more apart, and looks down to 0.1 kHz if it finds one group. Use frequencies at least 0.5 kHz apart. |
| A few WSPR cycles show only one or two receivers while the rest show dozens | Usually a few receivers with a wrong clock reporting your signal in the slot where you skipped a transmission. The app leaves those slots out and lists them above the table. If you really transmitted in one (a weak band can do this), pick it under **Count these slots as transmissions**, or every antenna label after it is one step off. |
| "wspr.live seems to be missing most of the reports for ... of your transmissions" | wspr.live's own data has gaps, seen at the start of every hour in some 2024 dates. Spots from those transmissions are undercounted, which can favour the antenna that was on the air at other times. A recent test is not affected. |
| "Not enough data yet" / too close to call | Run more transmissions: at least 8 to 12, and 16 to 28 is better. Repeat on another day. See *Before you begin* in the Compare antennas guide. |
| "... not available right now" (RBN, wspr.live, NOAA or the MUF) | That service is down or slow. The rest of the page still works. Try again in a few minutes. |
| Save video gives a .webm file, not .mp4 | Your browser can't record MP4. Use Chrome or Edge. |
| Loading is slow | A finished day from the last month comes from the collector in seconds. An older day is a large RBN download, and each day in a range is its own download. A day is kept once read, so it is quick the next time. |
