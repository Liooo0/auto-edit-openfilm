#!/usr/bin/env python3
"""Detect face boxes with macOS Vision framework. Usage: detect_faces.py <img...>"""
import sys, os, json
import Vision
from Foundation import NSURL
from Quartz import CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex

def detect(path):
    url = NSURL.fileURLWithPath_(path)
    src = CGImageSourceCreateWithURL(url, None)
    if src is None:
        return []
    img = CGImageSourceCreateImageAtIndex(src, 0, None)
    if img is None:
        return []
    req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None)
    ok, err = handler.performRequests_error_([req], None)
    out = []
    for obs in (req.results() or []):
        bb = obs.boundingBox()
        out.append({
            "x": round(bb.origin.x, 4), "y": round(bb.origin.y, 4),
            "w": round(bb.size.width, 4), "h": round(bb.size.height, 4),
            "conf": round(float(obs.confidence()), 3),
        })
    return out

if __name__ == "__main__":
    args = sys.argv[1:]
    res = {}
    for p in args:
        res[os.path.basename(p)] = detect(p)
    print(json.dumps(res, ensure_ascii=False))
