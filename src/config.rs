//! Configuration and path resolution for the FerroLoom native mod.

use std::ffi::{OsStr, OsString};
use std::fmt;
use std::path::{Path, PathBuf};

use mod_api::RegistrationContext;

pub const ENV_FABRIC_MODS: &str = "FERROLOOM_FABRIC_MODS";
pub const ENV_BRIDGE_DIR: &str = "FERROLOOM_BRIDGE_DIR";
pub const ENV_JAVA: &str = "FERROLOOM_JAVA";

/// Resolved paths used to launch the bridge JVM.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    /// Horizon's instance directory; also passed to the bridge as `--game-dir`.
    pub instance_dir: PathBuf,
    /// Directory scanned by Fabric Loader for mod jars.
    pub mods_dir: PathBuf,
    /// Directory containing `ferroloom-bridge.jar` and the Java runtime jars.
    pub bridge_dir: PathBuf,
    /// Java executable to run.
    pub java: PathBuf,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ConfigError {
    InstanceDirUnavailable,
    UnsupportedInstanceDirectory,
    JavaNotFound { detail: String },
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InstanceDirUnavailable => {
                f.write_str("instance directory is unavailable from Horizon")
            }
            Self::UnsupportedInstanceDirectory => {
                f.write_str("instance directory uses an unsupported path encoding on this platform")
            }
            Self::JavaNotFound { detail } => write!(f, "Java executable not found: {detail}"),
        }
    }
}

impl std::error::Error for ConfigError {}

/// Snapshot of the relevant environment variables.
///
/// Kept separate from `std::env` so configuration and tests are deterministic.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Env {
    pub fabric_mods: Option<OsString>,
    pub bridge_dir: Option<OsString>,
    pub java: Option<OsString>,
    pub java_home: Option<OsString>,
    pub path: Option<OsString>,
}

impl Env {
    pub fn from_process() -> Self {
        Self {
            fabric_mods: std::env::var_os(ENV_FABRIC_MODS),
            bridge_dir: std::env::var_os(ENV_BRIDGE_DIR),
            java: std::env::var_os(ENV_JAVA),
            java_home: std::env::var_os("JAVA_HOME"),
            path: std::env::var_os("PATH"),
        }
    }

    pub fn resolve(&self, instance_dir: &Path) -> Result<Config, ConfigError> {
        let instance_dir = instance_dir.to_path_buf();
        let mods_dir = non_empty(self.fabric_mods.as_deref())
            .map(PathBuf::from)
            .unwrap_or_else(|| instance_dir.join("fabric-mods"));
        let bridge_dir = non_empty(self.bridge_dir.as_deref())
            .map(PathBuf::from)
            .unwrap_or_else(|| instance_dir.join("ferroloom").join("bridge"));
        let java = resolve_java(self)?;

        Ok(Config {
            instance_dir,
            mods_dir,
            bridge_dir,
            java,
        })
    }
}

/// Resolves configuration from Horizon's registration context and the process environment.
pub fn resolve(context: &RegistrationContext) -> Result<Config, ConfigError> {
    let directory = context
        .instance_dir()
        .map_err(|_| ConfigError::InstanceDirUnavailable)?;
    let instance_dir = instance_directory_to_path(directory)?;
    Env::from_process().resolve(&instance_dir)
}

/// Converts Horizon's lossless instance directory value into a `PathBuf`.
pub fn instance_directory_to_path(
    directory: &mod_api::InstanceDirectory,
) -> Result<PathBuf, ConfigError> {
    #[cfg(unix)]
    if let mod_api::InstanceDirectory::Unix(bytes) = directory {
        use std::os::unix::ffi::OsStringExt;
        return Ok(PathBuf::from(OsString::from_vec(bytes.clone())));
    }
    #[cfg(windows)]
    if let mod_api::InstanceDirectory::Windows(units) = directory {
        use std::os::windows::ffi::OsStringExt;
        return Ok(PathBuf::from(OsString::from_wide(units)));
    }
    let _ = directory;
    Err(ConfigError::UnsupportedInstanceDirectory)
}

fn non_empty(value: Option<&OsStr>) -> Option<&OsStr> {
    value.filter(|value| !value.is_empty())
}

fn resolve_java(env: &Env) -> Result<PathBuf, ConfigError> {
    if let Some(raw) = non_empty(env.java.as_deref()) {
        let path = PathBuf::from(raw);
        if is_executable_file(&path) {
            return Ok(path);
        }
        if path.components().count() == 1
            && let Some(found) = find_on_path(&path, env.path.as_deref())
        {
            return Ok(found);
        }
        return Err(ConfigError::JavaNotFound {
            detail: format!("{ENV_JAVA}={} is not an executable file", path.display()),
        });
    }

    if let Some(java_home) = non_empty(env.java_home.as_deref()) {
        let candidate = PathBuf::from(java_home).join("bin").join(java_exe_name());
        if is_executable_file(&candidate) {
            return Ok(candidate);
        }
    }

    if let Some(found) = find_on_path(Path::new(java_exe_name()), env.path.as_deref()) {
        return Ok(found);
    }

    let java_home_note = match non_empty(env.java_home.as_deref()) {
        Some(home) => format!("JAVA_HOME={}", Path::new(home).display()),
        None => "JAVA_HOME unset".to_owned(),
    };
    Err(ConfigError::JavaNotFound {
        detail: format!("tried {ENV_JAVA} (unset), {java_home_note}, PATH"),
    })
}

fn find_on_path(name: &Path, path_value: Option<&OsStr>) -> Option<PathBuf> {
    let path_value = path_value?;
    if name.components().count() != 1 {
        return None;
    }
    std::env::split_paths(path_value)
        .map(|directory| directory.join(name))
        .find(|candidate| is_executable_file(candidate))
}

fn java_exe_name() -> &'static str {
    if cfg!(windows) { "java.exe" } else { "java" }
}

fn is_executable_file(path: &Path) -> bool {
    let Ok(metadata) = std::fs::metadata(path) else {
        return false;
    };
    if !metadata.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        metadata.permissions().mode() & 0o111 != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    static NEXT_ID: AtomicU64 = AtomicU64::new(0);

    struct TempDir(PathBuf);

    impl TempDir {
        fn new(label: &str) -> Self {
            let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!(
                "ferroloom-config-test-{}-{label}-{id}",
                std::process::id()
            ));
            std::fs::create_dir_all(&path).expect("create temp dir");
            Self(path)
        }

        fn path(&self) -> &Path {
            &self.0
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn write_executable(path: &Path) {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).expect("create parent");
        }
        std::fs::write(path, b"#!/bin/sh\nexit 0\n").expect("write fake executable");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mut permissions = std::fs::metadata(path).unwrap().permissions();
            permissions.set_mode(0o755);
            std::fs::set_permissions(path, permissions).unwrap();
        }
    }

    #[test]
    fn default_paths_live_under_the_instance_directory() {
        let temp = TempDir::new("defaults");
        let java = temp.path().join("java");
        write_executable(&java);
        let env = Env {
            java: Some(java.clone().into_os_string()),
            ..Env::default()
        };

        let config = env.resolve(temp.path()).unwrap();
        assert_eq!(config.instance_dir, temp.path());
        assert_eq!(config.mods_dir, temp.path().join("fabric-mods"));
        assert_eq!(
            config.bridge_dir,
            temp.path().join("ferroloom").join("bridge")
        );
        assert_eq!(config.java, java);
    }

    #[test]
    fn environment_overrides_paths() {
        let temp = TempDir::new("overrides");
        let java = temp.path().join("custom-java");
        write_executable(&java);
        let mods = temp.path().join("custom-mods");
        let bridge = temp.path().join("custom-bridge");
        let env = Env {
            fabric_mods: Some(mods.clone().into_os_string()),
            bridge_dir: Some(bridge.clone().into_os_string()),
            java: Some(java.clone().into_os_string()),
            ..Env::default()
        };

        let config = env.resolve(temp.path()).unwrap();
        assert_eq!(config.mods_dir, mods);
        assert_eq!(config.bridge_dir, bridge);
        assert_eq!(config.java, java);
    }

    #[test]
    fn finds_java_in_java_home_then_path() {
        let temp = TempDir::new("locate-java");
        let java_home = temp.path().join("jdk");
        let java_in_home = java_home.join("bin").join(java_exe_name());
        write_executable(&java_in_home);
        let env = Env {
            java_home: Some(java_home.into_os_string()),
            ..Env::default()
        };
        assert_eq!(env.resolve(temp.path()).unwrap().java, java_in_home);

        let path_dir = temp.path().join("bin");
        let java_on_path = path_dir.join(java_exe_name());
        write_executable(&java_on_path);
        let env = Env {
            path: Some(path_dir.into_os_string()),
            ..Env::default()
        };
        assert_eq!(env.resolve(temp.path()).unwrap().java, java_on_path);
    }

    #[test]
    fn reports_missing_java() {
        let temp = TempDir::new("missing-java");
        let missing = temp.path().join("does-not-exist").join("java");
        let env = Env {
            java: Some(missing.into_os_string()),
            ..Env::default()
        };
        let error = env
            .resolve(temp.path())
            .expect_err("missing java must fail");
        assert!(matches!(error, ConfigError::JavaNotFound { .. }));
        assert!(error.to_string().contains("FERROLOOM_JAVA"));
    }

    #[test]
    fn reports_missing_java_when_nothing_is_available() {
        let temp = TempDir::new("no-java");
        let env = Env {
            java_home: Some(temp.path().join("no-jdk").into_os_string()),
            path: Some(temp.path().join("empty-path").into_os_string()),
            ..Env::default()
        };
        let error = env.resolve(temp.path()).expect_err("no java must fail");
        assert!(matches!(error, ConfigError::JavaNotFound { .. }));
    }

    #[cfg(unix)]
    #[test]
    fn converts_horizon_instance_directory() {
        let directory = mod_api::InstanceDirectory::Unix(b"/tmp/ferroloom instance".to_vec());
        assert_eq!(
            instance_directory_to_path(&directory).unwrap(),
            PathBuf::from("/tmp/ferroloom instance")
        );
    }
}
