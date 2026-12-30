# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Headless browser for UI tests, screenshots and icon rendering. Not part of the app image.
#   docker build -t koalasift-uitest:local tests/ui
#   docker rmi koalasift-uitest:local   (remove when done)
FROM mcr.microsoft.com/playwright/python:v1.49.0-noble
RUN pip install --no-cache-dir playwright==1.49.0
LABEL org.koalasift.project="koalasift"
WORKDIR /work
