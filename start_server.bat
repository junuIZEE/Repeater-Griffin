@echo off
rem Repeater laptop: run the iperf3 server the client measures against. Keep this window open.
title Repeater Griffin iperf3 server (port 5201)
echo Repeater Griffin iperf3 server, port 5201. Keep this window open; close it to stop.
echo If Windows Firewall asks, allow iperf3 on private and public networks.
iperf3 -s -p 5201
echo.
echo iperf3 stopped. If it never started, install it (winget install iperf3) and make sure it is on PATH.
pause
