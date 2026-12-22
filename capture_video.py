#!/usr/bin/env python
import logging as log
import subprocess
import shlex
import os
import time
import threading
import shutil
import signal
import glob
import json
import argparse
import random

verbose = True
global_path = "/home/storage"
dailiy_pref = ".daily"
fast_pref = "fast"
VERSION="1.1.1"

log.basicConfig(format="%(asctime)-15s %(levelname)s %(funcName)s: %(message)s", level=log.DEBUG)

def process_cmdline():
    parser = argparse.ArgumentParser(description='Capture video from camera')
    parser.add_argument('--config', '-c', action='store', dest='config_json', type=str, help='Config file name', default='capture_video.json')
    return parser.parse_args()

def read_config(config):
    data = {}
    try:
        with open(config) as json_file:
            data = json.load(json_file)
    except:
        log.warning("Unable to read config file %s" % (config))
    return data

def cmd_sync(cmd):
    try:
        cmd = shlex.split(cmd)
        cmd[0] = shutil.which(cmd[0])
        if verbose: log.debug("%s" % (cmd))
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.wait()
        ret = p.returncode
        out = p.stdout.read().decode().split('\n')
        err = p.stderr.read().decode().split('\n')
        if ret != 0: log.warning("%s" % (str(err)))
    except Exception as e:
        log.error(str(e))
        ret = 234
        out = ['']
    return ret, out

def cmd_sync_cancel(cmd, stop, timeout = 0):
    try:
        if timeout:
            btime = time.time()
        cmd = shlex.split(cmd)
        cmd[0] = shutil.which(cmd[0])
        if verbose: log.debug("%d: %s" % (timeout, cmd))
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        terminated = 0
        while p.poll() is None:
            if timeout:
                if time.time() - btime > timeout and terminated == 0:
                    log.warning("Timeout expired, trying to terminate process")
                    p.send_signal(signal.SIGTERM)
                    terminated = 1
            if stop() and terminated == 0:
                log.debug("Stop received, terminate active process")
                p.send_signal(signal.SIGTERM)
                terminated = 1
            if terminated > 0:
                if terminated > 100:
                    log.error("Unable terminate process, kill it")
                    p.send_signal(signal.SIGKILL)
                terminated += 1
            time.sleep(0.1)

        ret = p.returncode
        out = p.stdout.read().decode().split('\n')
        err = p.stderr.read().decode().split('\n')
        if ret != 0: log.warning("%s" % (str(err)))
    except Exception as e:
        log.error(str(e))
        ret = 234
        out = ['']
    return ret, out

def create_dir_if_not_exist(path):
    if not os.path.isdir(path):
        try:
            log.debug("Create dir %s" % (path))
            os.mkdir(path)
        except:
            log.debug("Unable to create dir %s" % (path))
            exit(20)

def convert_size_pref(size):
    ctab = { 'K':1024, 'M':1048576, 'G':1073741824, 'T':1099511627776 }
    size = str(size)
    pref = size[-1]
    if not ctab.get(pref, None): return int(size)
    return int(size[:-1]) * ctab[pref]

def get_oldest_file(path):
    log.debug("Find oldest file in %s", path)

    try:
        names = os.listdir(path)
    except OSError as e:
        log.warning("Cannot list %s: %s", path, e)
        return None

    files = [os.path.join(path, n) for n in names
             if os.path.isfile(os.path.join(path, n))]

    if not files:
        return None

    def key(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return float("inf")

    return os.path.abspath(min(files, key=key))

def remove_oldest_file(path):
    log.debug("Remove oldest file by path %s" % (path))
    oldest_file = get_oldest_file(path)
    if oldest_file:
        log.debug("Remove oldest file: %s" % (oldest_file))
        os.remove(oldest_file)
    else:
        log.warning("Unable to remove file in: %s" % (path))

def create_fast_video(cam, init_file):
    if os.path.isfile(init_file):
        init_path = os.path.splitext(init_file)[0]
        h264_file = init_path +  ".h264"
        log.debug("Speedup video #1: %s => %s" % (init_file, h264_file))
        cmd = "/usr/bin/ffmpeg -y -v quiet -skip_frame nokey -i %s -vsync vfr %s" % (init_file, h264_file)
        cmd_sync(cmd)
        os.remove(init_file)

        if os.path.isfile(h264_file):
            speedup_file = init_path + ".fast.mp4"
            log.debug("Speedup video #2: %s => %s" % (h264_file, speedup_file))
            cmd = "/usr/bin/ffmpeg -y -v quiet -i %s -vcodec %s %s" % (h264_file, "hevc" if cam.get('hevc_encode', None) == 'yes' else "h264", speedup_file)
            cmd_sync(cmd)
            os.remove(h264_file)
            fast_file = os.path.dirname(init_file) + '/' + fast_pref + '/' + os.path.basename(speedup_file)
            if os.path.isfile(speedup_file):
                log.debug("Move: %s => %s" % (speedup_file, fast_file))
                shutil.move(speedup_file, fast_file)
            else:
                log.warning("Fast file %s not exist" % (speedup_file))
        else:
            log.warning("H264 file %s not exist" % (h264_file))
    else:
        log.warning("Original file %s not exist" % (init_file))

def check_space(cam, e2):
    if not e2.is_set():
        return
    e2.clear()

    path = global_path + '/' + cam['name']
    lim_sp = convert_size_pref(cam['limit'])
    lim_sp_fast = convert_size_pref(cam['limit_fast'])

    res, space = cmd_sync('du -sb %s --exclude=%s/%s' % (path, path, fast_pref))
    res, sp_fast = cmd_sync('du -sb %s/%s' % (path, fast_pref))
    try:
        cur_sp = int(space[0].split()[0])
        fast_sp = int(sp_fast[0].split()[0])
        log.debug("Path: %s; Used for main videos: %dM of: %dM, for fast videos: %dM of %dM" %
                  (path, cur_sp/(1024*1024), lim_sp/(1024*1024), fast_sp/(1024*1024), lim_sp_fast/(1024*1024)))

        if cur_sp > lim_sp:
            ofile = get_oldest_file(path)
            if ofile:
                create_fast_video(cam, ofile)
            time.sleep(300)
        if fast_sp > lim_sp_fast:
            remove_oldest_file("%s/%s" % (path, fast_pref))
    except Exception as e:
        log.warning("Unable to cleanup old files: %s" % (str(e)))
    e2.set()

def check_motion(cam, fname, e):
    e.clear()
    log.debug("Check motion: %s" % (fname))
    if os.path.getsize(fname) < (10 * 1024):
        log.warning("File has invalid size %d, remove it" % (os.path.getsize(fname)))
        os.remove(fname)
        cam["statistic"]["video_record_fail"] += 1
    else:
        if cam.get('experimental', None):
            #log.debug("Experimental option enabled")
            #res, out = cmd_sync('/usr/bin/ffmpeg -i %s -an -filter:v "select=gt(scene\,0.001),mpdecimate,setpts=N/FRAME_RATE/TB" -b:v 570K %s.mp4' % (fname, fname))
            #if os.path.isfile("%s.mp4" % (fname)):
            #    log.debug("Replace: %s.mp4 => %s" % (fname, fname))
            #    os.remove(fname)
            #    shutil.move("%s.mp4" % (fname), fname)
            res = 0
            out = ""
        else:
            res, out = cmd_sync('motion_detector -e %s -c -r -d -f "%s" %s' % ("-v" if verbose else "", fname, cam.get("motion_params", "")))

        if res != 0:
            log.warning("Motion detector return nonzero exitcode %d, remove file" % (res))
            if res != -8:
                os.remove(fname)
            cam["statistic"]["video_detect_fail"] += 1
        else:
            if os.path.isfile(fname):
                fdst = "%s/%s" % (cam['path'], '.'.join(fname.split('/')[-1].split('.')[-2:]))
                log.debug("Move: %s => %s" % (fname, fdst))
                try:
                    shutil.move(fname, fdst)
                except:
                    pass
                cam["statistic"]["video_ok"] += 1
            else:
                cam["statistic"]["video_not_detect"] += 1

        log.debug("Result: %s" % (out))
    e.set()

def process_daily(path, cam, e):
    e.wait()

    if not os.path.isdir(path):
        log.warning("Unable to process daily video with path: %s" % (path))
        return

    init_path = path
    path = path + dailiy_pref
    # todo: handle exception - end of space
    shutil.move(init_path, path)
    lst_file = init_path + ".txt"
    out_file = init_path + ".mp4"

    log.debug("Process daily video: %s" % (path))
    list_of_all_files = os.listdir(path)
    list_of_files = [path + "/" + f for f in list_of_all_files if f.endswith(".mp4")]
    #list_of_h264 = [path + "/" + f for f in list_of_all_files if f.endswith(".h264")]

    if list_of_files:
        list_of_files.sort(key=os.path.getctime)
        #list_of_h264.sort(key=os.path.getctime)

        log.debug("Concat video: %s, total: %s" % (out_file, len(list_of_files)))
        #log.debug("%s" % (list_of_files))
        try:
            with open(lst_file, "w") as flist:
                for f in list_of_files: flist.write("file " + f + "\n")
            cmd = '/usr/bin/ffmpeg -y -v quiet -f concat -safe 0 -i %s -vcodec copy -acodec copy -movflags +faststart %s' % (lst_file, out_file)
            cmd_sync(cmd)
            os.remove(lst_file)
        except:
            log.warning("Unable to open file to write: %s" % (lst_file))

        if os.path.isfile(out_file):
            if cam.get('upload', None) == 'yes':
                log.debug("Upload to Youtube")
                dt = path.split('/')[-1].split('.')[0]
                title = "%s: [%s] %s" % (cam['location'], cam['name'], dt)
                desc = "OUTDOOR: %s" % (title)
                tags = "outdoor, vaya"
                recdate = "%sT23:59:59.000Z" % (dt)
                deflang = "ru"
                playlist = cam['location']

                cmd = ('/usr/local/bin/youtube-upload --title="%s" --description="%s" --tags="%s" --recording-date="%s" --default-language="%s" --playlist="%s" %s' %
                        (title, desc, tags, recdate, deflang, playlist, out_file))
                res, out = cmd_sync(cmd)
                log.debug("[%s]" % (out))
        else:
            log.warning("Concat failure: %s" % (out_file))

    shutil.rmtree(path)
    log.debug("Finished daily video: %s" % (path))

def clean_statistic(cam):
    cam["statistic"] = {"total":0, "video_ok":0, "video_not_detect":0 ,"video_record_fail":0, "video_detect_fail":0, "camera_fail":0}

def check_old_dir(path):
    list_of_files = os.listdir(path)
    oldest_dir = None
    if list_of_files:
        list_of_files = ["%s/%s" % (path, x) for x in list_of_files]
        dirs = [d for d in list_of_files if os.path.isdir(d) and dailiy_pref not in d and fast_pref not in d]
        if len(dirs) > 1:
            oldest_dir = os.path.abspath(min(dirs, key=os.path.getctime))
    return oldest_dir

def camera_capture(cam, stop):
    e = threading.Event()
    e2 = threading.Event()
    e2.set()
    clean_statistic(cam)
    while not stop():
        tm = time.localtime(time.time())
        log.debug("Camera statistic: [%s]" % (cam["statistic"]))
        new_path = cam_dir + '/' + time.strftime("%Y-%m-%d", tm)
        if not cam.get('path', None) or cam['path'] != new_path:
            if cam.get('path', None) and os.path.isdir(cam['path']):
                # clear statistic daily
                clean_statistic(cam)
                pd = threading.Thread(target=process_daily, args=(cam['path'], cam, e, ))
                pd.daemon = True
                pd.start()
            cam['path'] = new_path
            create_dir_if_not_exist(cam['path'])

        url = cam['url'] % (cam['ip'], cam['port'])
        fname = '%s/%s.%s.mp4' % ('/tmp', cam['name'], time.strftime("%H-%M-%S", tm))
        log.debug("Start capturing: [%s] => [%s]" % (url, fname))
        video_length = cam.get('length', 300)
        video_length -= random.randrange(int(video_length * 0.3))
        cmd = ('/usr/bin/ffmpeg -y -hide_banner -v quiet -rtsp_transport %s -timeout 15000000 -i "%s" -vcodec copy -acodec aac -b:a 64k -dn -t %s "%s"' %
                (cam.get('rtsp_transport', 'tcp'), url, video_length, fname))
        res, out = cmd_sync_cancel(cmd, stop, video_length + 15)
        cam["statistic"]["total"] += 1

        if not os.path.isfile(fname):
            if not stop():
                cam["statistic"]["camera_fail"] += 1
                log.warning("Video not found, wait for camera %s" % (cam['name']))
                time.sleep(10)
        else:
            ds = threading.Thread(target=check_space, args=(cam, e2, ))
            ds.daemon = True
            ds.start()
            mt = threading.Thread(target=check_motion, args=(cam, fname, e, ))
            mt.daemon = True
            mt.start()
            odir = check_old_dir(global_path + '/' + cam['name'])
            if odir:
                po = threading.Thread(target=process_daily, args=(odir, cam, e, ))
                po.daemon = True
                po.start()

    log.debug("Camera statistic: [%s]" % (cam["statistic"]))

def handle_exit(sig, frame):
    raise(SystemExit)

signal.signal(signal.SIGTERM, handle_exit)

log.debug("Capture video script version: %s" % (VERSION))
log.debug("Entering...")

arguments = process_cmdline()
camera = read_config(arguments.config_json)

if not camera:
    log.error("No camera info read from config");
    exit(10)

if not os.path.isdir(global_path):
    log.error("Path for video: %s - not exist" % (global_path));
    exit(20)

stop_threads = False
verbose = True if camera.get('verbose', "no") == "yes" else False

try:
    log.debug("Camera %s" % (camera))
    cam_dir = global_path + '/' + camera['name']
    fast_dir = cam_dir + '/' + fast_pref
    create_dir_if_not_exist(cam_dir)
    create_dir_if_not_exist(fast_dir)

    th = threading.Thread(target=camera_capture, args=(camera, lambda: stop_threads, ))
    th.daemon = True
    th.start()

    while True: time.sleep(1)

except:
    stop_threads = True
    while threading.active_count() > 1:
        time.sleep(0.1)

finally:
    pass
    #tmpfiles = glob.glob("/tmp/*.mp4")
    #for f in tmpfiles:
    #    log.debug("Remove: %s" % (f))
    #    os.remove(f)

log.debug("Exiting...")
