//! Shared server example with isolated per-test databases for the
//! pgtestkit sample workspace.

use pgtestkit::{BootstrapResult, TestCluster, fixtures::shared_test_cluster};
use rstest::rstest;

#[rstest]
#[case("orders_test")]
#[case("refunds_test")]
fn works_in_its_own_database(
    shared_test_cluster: &'static TestCluster,
    #[case] name: &str,
) -> BootstrapResult<()> {
    let database = shared_test_cluster.temporary_database(name)?;
    assert!(database.url().contains(name));

    // Run queries, then close the connections.
    drop(database); // This database goes. The server stays.
    Ok(())
}
