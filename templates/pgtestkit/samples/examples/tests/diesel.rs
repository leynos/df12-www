//! Diesel connection and SQL query example for the pgtestkit sample workspace.

use diesel::{prelude::*, sql_types::Integer};
use pgtestkit::{BootstrapResult, TestCluster};

#[derive(QueryableByName)]
struct Row {
    #[diesel(sql_type = Integer)]
    value: i32,
}

#[test]
fn runs_a_query() -> BootstrapResult<()> {
    let cluster = TestCluster::new()?;
    let mut database = cluster.connection().diesel_connection("postgres")?;

    let rows: Vec<Row> = diesel::sql_query("SELECT 1 AS value")
        .load(&mut database)
        .expect("the query should run");

    assert_eq!(rows[0].value, 1);
    Ok(())
}
