//! rein — single-file launcher.
//!
//! The binary carries a compressed CPython 3.12 runtime with `rein` and its
//! dependencies already installed. On first run it unpacks that payload into a
//! version-keyed cache directory and then execs it; every run after that starts
//! immediately. The target machine needs no Python, no pip, no venv and no
//! network — only this file.
//!
//! Why unpack instead of running from memory: a Python interpreter needs its
//! stdlib as real files on disk (imports, `.py` sources, extension modules), so
//! "extract once, run many" is the honest design. The extraction is atomic
//! (unpack to a temp dir, then rename) and guarded by a lock file, so two
//! simultaneous first runs cannot half-write a runtime.

use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{exit, Command};
use std::time::{Duration, Instant, SystemTime};

/// The runtime, zstd-compressed tar, embedded at compile time.
const PAYLOAD: &[u8] = include_bytes!("../payload.tar.zst");
const VERSION: &str = env!("CARGO_PKG_VERSION");
const MARKER: &str = ".rein-runtime-ok";
const LOCK_STALE: Duration = Duration::from_secs(300);

/// Keep `prog` looking like `rein` in argparse output rather than `cli.py`.
const BOOTSTRAP: &str =
    "import sys; sys.argv[0]='rein'; from rein.cli import main; sys.exit(main())";

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();

    if args.iter().any(|a| a == "--rein-info") {
        info();
        return;
    }

    let runtime = match ensure_runtime() {
        Ok(p) => p,
        Err(e) => {
            eprintln!("rein: could not prepare its runtime: {e}");
            eprintln!("rein: cache directory is {}", cache_root().display());
            exit(70);
        }
    };

    let status = Command::new(runtime.join("bin/python3"))
        .arg("-c")
        .arg(BOOTSTRAP)
        .args(&args)
        .status();

    match status {
        Ok(s) => exit(s.code().unwrap_or(70)),
        Err(e) => {
            eprintln!("rein: could not start the runtime: {e}");
            exit(70);
        }
    }
}

fn cache_root() -> PathBuf {
    if let Ok(dir) = env::var("REIN_CACHE_DIR") {
        return PathBuf::from(dir);
    }
    let home = env::var("HOME").unwrap_or_else(|_| ".".into());
    if cfg!(target_os = "macos") {
        PathBuf::from(home).join("Library/Caches/rein")
    } else {
        let base = env::var("XDG_CACHE_HOME").unwrap_or_else(|_| format!("{home}/.cache"));
        PathBuf::from(base).join("rein")
    }
}

fn runtime_dir() -> PathBuf {
    cache_root().join(VERSION).join("runtime")
}

fn ready(dir: &Path) -> bool {
    dir.join(MARKER).is_file() && dir.join("bin").join("python3").is_file()
}

fn ensure_runtime() -> io::Result<PathBuf> {
    let dir = runtime_dir();
    if ready(&dir) {
        return Ok(dir);
    }

    let parent = dir
        .parent()
        .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "cache path has no parent"))?
        .to_path_buf();
    fs::create_dir_all(&parent)?;

    // One writer at a time; a lock left by a killed run is taken over after
    // LOCK_STALE so a crash cannot wedge the tool forever.
    let lock = acquire_lock(&parent)?;

    // Another process may have finished the job while we waited.
    if ready(&dir) {
        drop(lock);
        return Ok(dir);
    }

    let started = Instant::now();
    unpack(&parent, &dir)?;
    drop(lock);

    eprintln!(
        "rein: prepared its runtime in {:.1}s (first run only) — {}",
        started.elapsed().as_secs_f64(),
        dir.display()
    );
    Ok(dir)
}

fn acquire_lock(parent: &Path) -> io::Result<File> {
    let path = parent.join(".lock");
    let deadline = Instant::now() + LOCK_STALE;
    loop {
        match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(f) => return Ok(f),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => {
                let stale = fs::metadata(&path)
                    .and_then(|m| m.modified())
                    .map(|t| {
                        SystemTime::now()
                            .duration_since(t)
                            .map(|d| d > LOCK_STALE)
                            .unwrap_or(false)
                    })
                    .unwrap_or(true);
                if stale {
                    let _ = fs::remove_file(&path);
                    continue;
                }
                if Instant::now() > deadline {
                    return Err(io::Error::new(
                        io::ErrorKind::TimedOut,
                        "another rein process is still unpacking the runtime",
                    ));
                }
                std::thread::sleep(Duration::from_millis(250));
            }
            Err(e) => return Err(e),
        }
    }
}

fn unpack(parent: &Path, dir: &Path) -> io::Result<()> {
    let tmp = parent.join(format!(".tmp-{}", std::process::id()));
    let _ = fs::remove_dir_all(&tmp);
    fs::create_dir_all(&tmp)?;

    let decoder = zstd::Decoder::new(BufReader::new(PAYLOAD))?;
    let mut archive = tar::Archive::new(decoder);
    archive.unpack(&tmp)?;

    let mut marker = File::create(tmp.join(MARKER))?;
    writeln!(marker, "{VERSION} {} bytes", PAYLOAD.len())?;
    drop(marker);

    match fs::rename(&tmp, dir) {
        Ok(()) => Ok(()),
        Err(e) => {
            // Lost a race with another process: their runtime is as good as ours.
            let _ = fs::remove_dir_all(&tmp);
            if ready(dir) {
                Ok(())
            } else {
                Err(e)
            }
        }
    }
}

fn info() {
    let dir = runtime_dir();
    let is_ready = ready(&dir);
    println!("rein launcher {VERSION}");
    println!(
        "payload          {:.1} MB embedded, zstd + tar",
        PAYLOAD.len() as f64 / 1_048_576.0
    );
    println!("cache            {}", dir.display());
    println!(
        "runtime          {}",
        if is_ready { "ready (warm start)" } else { "not unpacked yet (first run will unpack it)" }
    );
    println!("python           carried by this binary — no interpreter needed on the host");
    if let Ok(exe) = env::current_exe() {
        let size = fs::metadata(&exe).map(|m| m.len()).unwrap_or(0);
        println!("launcher binary  {:.1} MB  {}", size as f64 / 1_048_576.0, exe.display());
    }
}
