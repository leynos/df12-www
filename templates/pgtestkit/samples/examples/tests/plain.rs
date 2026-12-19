//! Plain Rust cluster example that stops PostgreSQL on drop for the
//! pgtestkit sample workspace.

use pgtestkit::{BootstrapResult, TestCluster};

#[test]
fn stops_on_request() -> BootstrapResult<()> {
    let cluster = TestCluster::new()?;

    let url = cluster.connection().database_url("postgres");
    // Hand the URL to any PostgreSQL client.
    assert!(url.starts_with("postgresql://"));

    drop(cluster); // PostgreSQL stops here.
    Ok(())
}
