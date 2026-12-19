//! Quick-start integration test obtaining and checking an ephemeral
//! PostgreSQL connection URL in the pgtestkit sample workspace.

use pgtestkit::{TestCluster, fixtures::test_cluster};
use rstest::rstest;

#[rstest]
fn connects_to_postgres(test_cluster: TestCluster) {
    let url = test_cluster.connection().database_url("postgres");
    assert!(url.starts_with("postgresql://"));
}
