//! The app's own warnings and errors, in the log the helper writes to (%LOCALAPPDATA%\StemSplitterZ\StemSplitterZ.log):
//! what the Rust side and the page run into, so a problem on someone's PC can be read there afterwards.
use std::fs::OpenOptions;
use std::io::Write;
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::helper::support;

const LONGEST: u64 = 5 << 20; // a log past 5 MB becomes StemSplitterZ.old.log when the app starts
const FROM_PAGE: u32 = 200; // the page's messages each time the app runs, so one stuck in a loop cannot fill the disk

static PAGE: AtomicU32 = AtomicU32::new(0);

/// A line in the log: the time (UTC, as the helper's own lines are local time), the level and what happened.
pub fn write(level: &str, text: &str) {
    let path = support().join("StemSplitterZ.log");
    let _ = std::fs::create_dir_all(support());
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "{} UTC {level} app: {}", now(), text.replace('\n', "\n    "));
    }
}

/// When the app starts: the old log put aside if it has grown long, and which app this is.
pub fn started() {
    let path = support().join("StemSplitterZ.log");
    if std::fs::metadata(&path).is_ok_and(|m| m.len() > LONGEST) {
        let _ = std::fs::rename(&path, support().join("StemSplitterZ.old.log"));
    }
    write("INFO", &format!("StemSplitterZ {} started ({} {})", env!("CARGO_PKG_VERSION"),
                           std::env::consts::OS, std::env::consts::ARCH));
}

/// A warning or error from the page: something its code did not expect, or a request that failed.
#[tauri::command]
pub fn log_problem(level: String, text: String) {
    if PAGE.fetch_add(1, Ordering::Relaxed) >= FROM_PAGE {
        return;
    }
    let level = if level == "ERROR" { "ERROR" } else { "WARNING" };
    write(level, &format!("page: {}", text.chars().take(2000).collect::<String>()));
}

/// 2026-12-31 18:04:05,123: the date from the days since 1970 (Howard Hinnant's civil_from_days).
fn now() -> String {
    let since = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let (secs, millis) = (since.as_secs() as i64, since.subsec_millis());
    let (days, rest) = (secs.div_euclid(86400), secs.rem_euclid(86400));
    let z = days + 719468;
    let era = z.div_euclid(146097);
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02} {:02}:{:02}:{:02},{millis:03}", rest / 3600, rest / 60 % 60, rest % 60)
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_time_reads_as_a_date() {
        let text = super::now();
        assert_eq!(text.len(), 23);
        assert!(text.starts_with("20") && &text[4..5] == "-" && &text[19..20] == ",");
    }
}
