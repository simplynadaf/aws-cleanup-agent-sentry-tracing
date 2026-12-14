#!/usr/bin/env python3
"""Render an HTML page to PNG:  python3 render.py page.html out.png W H [scale]"""
import sys
from playwright.sync_api import sync_playwright
src, out, w, h = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); sc = float(sys.argv[5]) if len(sys.argv) > 5 else 2
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=sc)
    pg.goto("file://" + __import__("os").path.abspath(src)); pg.wait_for_timeout(2500); pg.screenshot(path=out); b.close()
