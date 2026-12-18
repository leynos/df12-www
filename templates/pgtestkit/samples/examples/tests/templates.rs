//! Template database cloning example for the pgtestkit sample workspace.

use pgtestkit::{BootstrapResult, TestCluster};

#[test]
fn copies_start_the_same() -> BootstrapResult<()> {
    let cluster = TestCluster::new()?;

    // Prepare one database to copy from.
    cluster.create_database("app_template")?;
    // Create tables and load data in app_template here.

    // Give each test its own copy.
    cluster.create_database_from_template("orders_test", "app_template")?;
    cluster.create_database_from_template("refunds_test", "app_template")?;

    assert!(cluster.database_exists("orders_test")?);
    assert!(cluster.database_exists("refunds_test")?);
    Ok(())
}
