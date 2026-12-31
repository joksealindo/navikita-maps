#!/usr/bin/env python3
"""One-shot WGS84 geodesic validation for the BIG Overview Cuntel export.

Pure Python + NumPy + tifffile. Uses Vincenty inverse/direct on WGS84,
then the agreed NAVIKITA 10m / 50m distance median / 1m threshold method.
"""
from __future__ import print_function

import argparse
import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import tifffile

A = 6378137.0
F = 1.0 / 298.257223563
B = (1.0 - F) * A
INTERVAL = 10.0
WINDOW = 50.0
THRESHOLD = 1.0


def vincenty_inverse(lat1, lon1, lat2, lon2):
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    L = math.radians(lon2 - lon1)
    U1 = math.atan((1 - F) * math.tan(phi1))
    U2 = math.atan((1 - F) * math.tan(phi2))
    sinU1, cosU1 = math.sin(U1), math.cos(U1)
    sinU2, cosU2 = math.sin(U2), math.cos(U2)
    lam = L
    for _ in range(200):
        sinlam, coslam = math.sin(lam), math.cos(lam)
        x = cosU2 * sinlam
        y = cosU1 * sinU2 - sinU1 * cosU2 * coslam
        sinsigma = math.sqrt(x*x + y*y)
        if sinsigma == 0:
            return 0.0, 0.0
        cossigma = sinU1*sinU2 + cosU1*cosU2*coslam
        sigma = math.atan2(sinsigma, cossigma)
        sinalpha = cosU1*cosU2*sinlam / sinsigma
        cos2alpha = 1 - sinalpha*sinalpha
        cos2sigmam = 0.0 if cos2alpha == 0 else cossigma - 2*sinU1*sinU2/cos2alpha
        C = F/16*cos2alpha*(4 + F*(4 - 3*cos2alpha))
        newlam = L + (1-C)*F*sinalpha*(sigma + C*sinsigma*(cos2sigmam + C*cossigma*(-1 + 2*cos2sigmam*cos2sigmam)))
        if abs(newlam-lam) < 1e-12:
            lam = newlam
            break
        lam = newlam
    else:
        raise RuntimeError("Vincenty inverse gagal konvergen untuk segmen GPX")
    u2 = cos2alpha*(A*A-B*B)/(B*B)
    aa = 1 + u2/16384*(4096 + u2*(-768 + u2*(320-175*u2)))
    bb = u2/1024*(256 + u2*(-128 + u2*(74-47*u2)))
    dsigma = bb*sinsigma*(cos2sigmam + bb/4*(cossigma*(-1+2*cos2sigmam**2) - bb/6*cos2sigmam*(-3+4*sinsigma**2)*(-3+4*cos2sigmam**2)))
    distance = B*aa*(sigma-dsigma)
    azimuth = math.atan2(cosU2*math.sin(lam), cosU1*sinU2-sinU1*cosU2*math.cos(lam))
    return distance, azimuth


def vincenty_direct(lat, lon, azimuth, distance):
    alpha1 = azimuth
    phi1 = math.radians(lat)
    tanU1 = (1-F)*math.tan(phi1)
    cosU1 = 1/math.sqrt(1+tanU1*tanU1)
    sinU1 = tanU1*cosU1
    sigma1 = math.atan2(tanU1, math.cos(alpha1))
    sinalpha = cosU1*math.sin(alpha1)
    cos2alpha = 1-sinalpha*sinalpha
    u2 = cos2alpha*(A*A-B*B)/(B*B)
    aa = 1+u2/16384*(4096+u2*(-768+u2*(320-175*u2)))
    bb = u2/1024*(256+u2*(-128+u2*(74-47*u2)))
    sigma = distance/(B*aa)
    for _ in range(100):
        two = 2*sigma1+sigma
        ds = bb*math.sin(sigma)*(math.cos(two)+bb/4*(math.cos(sigma)*(-1+2*math.cos(two)**2)-bb/6*math.cos(two)*(-3+4*math.sin(sigma)**2)*(-3+4*math.cos(two)**2)))
        new = distance/(B*aa)+ds
        if abs(new-sigma)<1e-12:
            sigma=new
            break
        sigma=new
    tmp = sinU1*math.sin(sigma)-cosU1*math.cos(sigma)*math.cos(alpha1)
    phi2 = math.atan2(sinU1*math.cos(sigma)+cosU1*math.sin(sigma)*math.cos(alpha1),(1-F)*math.sqrt(sinalpha*sinalpha+tmp*tmp))
    lam = math.atan2(math.sin(sigma)*math.sin(alpha1),cosU1*math.cos(sigma)-sinU1*math.sin(sigma)*math.cos(alpha1))
    C = F/16*cos2alpha*(4+F*(4-3*cos2alpha))
    L = lam-(1-C)*F*sinalpha*(sigma+C*math.sin(sigma)*(math.cos(2*sigma1+sigma)+C*math.cos(sigma)*(-1+2*math.cos(2*sigma1+sigma)**2)))
    return math.degrees(phi2), lon+math.degrees(L)


def read_track(path):
    root=ET.parse(path).getroot()
    pts=[]
    for n in root.iter():
        if n.tag.rsplit("}",1)[-1]=="trkpt":
            pts.append((float(n.attrib["lat"]),float(n.attrib["lon"])))
    if len(pts)<2: raise ValueError("GPX harus memiliki minimal dua track point")
    return pts


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--gpx",required=True)
    p.add_argument("--tif",default="demnas-gpx-overview-export.tif")
    args=p.parse_args()
    pts=read_track(args.gpx)
    seg=[]; cum=[0.0]
    for x,y in zip(pts,pts[1:]):
        d,az=vincenty_inverse(x[0],x[1],y[0],y[1])
        seg.append((x,az,d)); cum.append(cum[-1]+d)
    total=cum[-1]
    ds=list(np.arange(0.0,total,INTERVAL))
    if not ds or total-ds[-1]>1e-6: ds.append(total)
    coords=[]; k=0
    for d in ds:
        while k<len(seg)-1 and d>cum[k+1]: k+=1
        start,az,_=seg[k]
        coords.append(vincenty_direct(start[0],start[1],az,d-cum[k]))

    with tifffile.TiffFile(args.tif) as tif:
        page=tif.pages[0]; arr=page.asarray().astype("float64")
        scale=page.tags["ModelPixelScaleTag"].value
        tie=page.tags["ModelTiepointTag"].value
    sx,sy=float(scale[0]),float(scale[1])
    ri,rj,_,x0,y0,_=[float(v) for v in tie[:6]]
    raw=np.full(len(coords),np.nan)
    for i,(lat,lon) in enumerate(coords):
        col=int(round(ri+(lon-x0)/sx))
        row=int(round(rj+(y0-lat)/sy))
        if 0<=row<arr.shape[0] and 0<=col<arr.shape[1]:
            v=float(arr[row,col])
            if math.isfinite(v) and -500<=v<=9000: raw[i]=v
    dist=np.asarray(ds)
    smooth=np.full(raw.shape,np.nan)
    for i,c in enumerate(dist):
        if not math.isfinite(raw[i]): continue
        m=(np.abs(dist-c)<=WINDOW/2+1e-9)&np.isfinite(raw)
        if m.any(): smooth[i]=float(np.median(raw[m]))
    gain=loss=0.0; pairs=0
    for i in range(1,len(smooth)):
        if not (math.isfinite(smooth[i-1]) and math.isfinite(smooth[i])): continue
        delta=smooth[i]-smooth[i-1]
        if delta>=THRESHOLD: gain+=delta
        elif delta<=-THRESHOLD: loss-=delta
        pairs+=1
    valid=int(np.isfinite(raw).sum())
    print(json.dumps({
        "method":"WGS84 Vincenty geodesic (NAVIKITA-compatible)",
        "distance_km":round(total/1000,3),
        "sample_interval_m":INTERVAL,
        "median_window_m":WINDOW,
        "threshold_m":THRESHOLD,
        "sample_count":len(raw),
        "valid_samples":valid,
        "coverage_percent":round(100*valid/len(raw),2),
        "valid_adjacent_pairs":pairs,
        "elevation_gain_m":round(gain,2),
        "elevation_loss_m":round(loss,2),
        "elevation_min_m":round(float(np.nanmin(smooth)),2) if np.isfinite(smooth).any() else None,
        "elevation_max_m":round(float(np.nanmax(smooth)),2) if np.isfinite(smooth).any() else None,
        "local_reference_gain_m":1433.56,
        "difference_from_local_m":round(gain-1433.56,2),
        "note":"Diagnostic comparison only; overview resolution/quality is not yet accepted for production."
    },indent=2))


if __name__=="__main__":
    main()
