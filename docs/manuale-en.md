# Getting started
Install Omni-Scanner on 64-bit Windows 10 or 11 and try a reading with simulated data. Demo mode works without equipment.
## Install and verify
1. Visit github.com/Catuzze/Omni-Scanner/releases and choose your version. Under Assets, download the file ending in -Setup.exe and its .sha256 file.
2. Open PowerShell in your download folder and run Get-FileHash .\\OmniScanner-{version}-Setup.exe -Algorithm SHA256. Compare the entire result with the hash in the .sha256 file. Stop if they differ.
3. Choose English or Italiano in Setup. The app uses that language on first launch. Updates keep your saved preference. Press F1 to check the version. Manual opens the local PDF in your current language.
Portable version. Extract the entire Portable ZIP to a writable folder and run OmniScanner.exe. Keep portable.flag next to the executable. To update, close the app, extract the new ZIP and transfer only the Data folder with your settings and logs.
## Try a reading
Open Modbus, enable Demo and select Connect. Open Read registers and select Read. Values in the table confirm your first reading. Press Ctrl+0 to return to Overview.
## Find a topic
02   Overview and shortcuts
03   Modbus TCP and RTU, diagnostics and simulation
04   Registers, conversions and CSV
05   Monitor, thresholds and lists
06   BACnet/IP and trend logs
07   Schedules, calendars, COV and alarms
08   Logs, updates and support
> Only work on systems you are authorized to use. Try changes in Demo first. Writing to a live device can affect the operation of connected equipment.
# Overview
Check the active session before interpreting data. Modbus and BACnet have independent connection states.
![Devices and recent activity in a Demo session.](img/panoramica-en.png)
## Switch tools
Use the Modbus, BACnet and Network buttons on the sidebar. Tab moves between quick actions. Press Enter or Space to activate one. Select a session device to open its details. The Modbus card counts the slaves found by Scan and those that answered Read registers or the Monitor.
## Quick tools · Ctrl+Shift+T
Convert DEC, HEX and BIN values, compare Modbus addresses or apply scaling. Compare shows the difference between a measurement and a reference. For errors choose the protocol and number base. Copy sends the result to the clipboard.
## Investigate a warning
Compare the time in Recent activity with the log at the bottom. An open connection does not guarantee that each reading is current. If the Monitor reports values outside the limits, open it and inspect the affected row.
## Adjust the view
Change the language and theme at the bottom left. Hold Ctrl and press plus or minus to zoom. Ctrl+Shift+N detaches the current page so you can keep the Monitor on a second screen.
# Modbus TCP and RTU
Have the device documentation at hand. Use an isolated test bench and agree on who controls the connection.
## Choose a connection
For TCP, enter an IP or host name or choose from the last 12 entries. Check the port and click Connect. The slave ID identifies the unit. If the connection opens but the read fails, check the selected unit as well.
RTU uses a serial port. Check the COM port, speed, parity, data bits and stop bits. Close other programs holding the port. If the bus already has a master, avoid starting a second polling cycle.
## Interpret results
Review the Demo results in Scan. The device count shows how many units replied. Compare response times and errors in Line diagnosis before starting a continuous read.
A timeout means a response did not arrive in time. A Modbus exception is a reply from the device. For an invalid address, check the table, addressing convention and data width on page 04.
## Compare two tests
Bus traffic pairs requests with responses. The passive bus view lets you observe serial communication without transmitting. Note the test time and compare it with the log.
In the lab, Server simulates a Modbus device for a test client. Use known values and compare them with the readings on the client. Stop the server after the test.
> Simulated response times in Demo tell you nothing about performance on the physical bus.
# Read registers
One register contains 16 bits. A FLOAT32 occupies two consecutive registers. A UINT64 needs four.
![Raw registers appear in the table and the interpreted value appears on the right.](img/modbus-en.png)
## Convert raw data
1. In Demo choose Holding Registers, address 0 with 0-based addressing and at least two registers. Select Read. The same first register is 1 in 1-based mode or 40001 in PLC notation.
2. Select the first row. Compare the FLOAT32 interpretations and byte order with the documented format. A plausible number alone cannot confirm the byte order.
3. In Map assign a name, type and unit. A raw reading of 235 with scale 0.1 and zero offset gives 23.5. Save the map for later use.
## Keep a sample
Start a continuous read and use Pause to inspect the values and acquisition time. Export CSV and check how your spreadsheet handles delimiters and decimal separators. Coils and discrete inputs each represent one bit.
# Monitor and thresholds
Try three measurements with an upper limit of 100. For samples of 99, 101 and 102, two values exceed the limit. A value of exactly 100 is within range.
![Three sample rows with a common upper limit.](img/monitor-en.png)
## Follow a reading
1. Open Monitor and choose Add row. Select the slave, table, address and type. Name the reading and check the scale and unit before entering the minimum and maximum. Leave an unused limit blank.
2. Select Start monitor. Select a row to inspect its chart. Press out of range to move to the next affected row. A red triangle indicates an error or a limit violation. An amber broken link indicates an offline slave.
## Export samples
The CSV includes the last 600 samples per row. At one sample per second this covers about 10 minutes. Check the count and time range before confirming. The file includes time without the date.
## Save and reopen
Save the list as JSON to reuse your settings. Renaming a row preserves its session history. When opening a list, duplicates count once and rows with reversed limits are skipped.
> If there are more than 1,000 distinct rows or no valid rows, the previous list stays open. Check the log before saving again.
# BACnet/IP and trend logs
In BACnet enable Demo, start the session and choose Find devices. In Explore, use View to group, sort or filter results. Search includes objects already read. Reset view clears filters.
![The trend-log,1 object shows temperature over time.](img/bacnet-en.png)
## From device to chart
1. Expand the device and select an object. In Properties check its name, type, instance and engineering unit. The present value describes one point in time.
2. Open trend-log,1. Compare points on the chart with the records below it. Select Re-read to refresh the history. Check record timestamps before interpreting gaps as periods of constant temperature.
3. Choose Export CSV to analyze samples. Use EDE export to share an object list with a configuration tool.
## Missing history
Some devices do not expose a Trend Log. To observe changes during the session, check whether the object supports COV monitoring, described on page 07.
# BACnet schedules and alarms
Try edits in Demo. A weekly schedule defines normal operation. A calendar groups special dates or periods.
## Review a draft
1. In Explore select a Schedule object. Wait for the read to finish. Write controls remain disabled while Reading in progress is visible.
2. Select a day and compare the time slots with the expected values. Check the default value and exceptions too. For special dates review the associated Calendar object.
3. Edit a time slot in Demo and select another object. Cancel the change of selection to keep your draft. Choose Discard changes only to abandon it. After confirming an edit, read the same object again and compare the result.
## Values and priorities
If a displayed value differs from your expectations, check the unit, date, time and active priorities. A higher priority command may override a schedule. Document the discrepancy before making changes.
## COV monitor and alarms
The COV monitor tracks change-of-value notifications from an object. Check that the subscription is active. A stable value may produce no notifications. Compare it with a fresh reading.
In Alarms review the source, time and state. Acknowledgement records that someone has seen the alarm. Check separately that the cause has been resolved and the condition has cleared.
> Use the BACnet simulator for bench tests. Close subscriptions and stop the simulation when you finish.
# BACnet commissioning and MS/TP
Tools has four views, chosen at the top: Search and networks, BBMD, Site check and Writes from file. In Tools, Site check reads the objects of the devices found in Explore. It lists objects out of service, reliability other than no-fault-detected, alarms, faults, local overrides, priorities in use and COV increments at 0. The check writes nothing.
## Before handover
1. Find the devices, then in Tools select Check. Leave Devices empty to check all of them, or enter for example 1001, 2001-2010.
2. Pick an issue in the filters. Double-click to open the object in Explore. For a priority left in manual, select the row and choose Relinquish priority: it writes null at that level only.
3. Export CSV to attach the list to your report.
## Writes from file
Writes from file loads a CSV with one write per line: device;object;property;value;priority, for example 1001;AV 3;present-value;21.5;8. The whole file is checked first: with one error nothing is written. Each line's result goes to the log.
## BACnet MS/TP from the serial port
In the BACnet bar choose MS/TP, the RS-485 adapter's port, the speed and a free MAC not higher than the devices' max master. The PC joins the ring as a master: Find devices, reads, writes, schedules and alarms work as on IP, only slower. After a few seconds the log says whether the token arrives.
> Bus listening never transmits. With MS/TP active the PC does transmit on the bus: use it only where you can add a master. In Bus listening, Export pcap saves the MS/TP frames for a packet analyzer.
# Troubleshooting and support
Save maps and lists before closing a session and keep any CSV files you need. Note the time of the issue and the version shown under F1.
## Common problems
Frozen readings. Check whether Pause is active, the Monitor has stopped or the slave is offline. Check the timestamp of the last sample.
Unexpected values. Compare raw data, addressing, type, byte order, scale and unit. Repeat the comparison with a known reference value.
If the local PDF is missing, the app tries to open the guide online. Find the installed version under Releases and download Omni-Scanner-EN.pdf from Assets.
## Logs and reports
Press F1 and open Log folder. Each day has its own file. Compare the time of the incident with session activity and error messages. In the log at the bottom, Search the log shows only messages containing your text; Esc clears it.
Select Report a problem, describe the steps and create the ZIP on your Desktop. The app does not send it. Inspect the contents and remove personal data, addresses, credentials and client references before sharing excerpts.
For issues reproducible in Demo use github.com/Catuzze/Omni-Scanner/issues. For confidential information see SECURITY.md in the project.
## Updates and licenses
Press F1 to check for updates. In portable mode select GitHub to download the new ZIP. Save your work and stop tests before updating. Check the version after restarting.
Terms and licenses includes third-party components. Omni-Scanner is distributed under GPL-3.0-only. Donations at ko-fi.com/catalindodu are optional.
