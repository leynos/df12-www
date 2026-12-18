//! Async Tokio cluster startup and shutdown example for the pgtestkit
//! sample workspace.

use pgtestkit::{BootstrapResult, TestCluster};

#[tokio::test]
async fn waits_for_the_server() -> BootstrapResult<()> {
    let cluster = TestCluster::start_async().await?;

    let url = cluster.connection().database_url("postgres");
    // Run async queries with sqlx or another client here.
    assert!(url.starts_with("postgresql://"));

    cluster.stop_async().await?;
    Ok(())
}
