//! Quick-start integration test connecting to an ephemeral PostgreSQL
//! server in the pgtestkit sample workspace.

use pgtestkit::{TestCluster, fixtures::test_cluster};
use rstest::rstest;

#[rstest]
fn connects_to_postgres(test_cluster: TestCluster) {
    let url = test_cluster.connection().database_url("postgres");
    assert!(url.starts_with("postgresql://"));
}
