INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'derived_from'
FROM backtest_port_beta_comparison_batch source
JOIN research_asset parent
  ON parent.source_table='backtest_model_comparison_batch'
 AND parent.source_id=source.source_model_comparison_batch_id::text
JOIN research_asset child
  ON child.source_table='backtest_port_beta_comparison_batch'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'diagnoses'
FROM backtest_port_beta_exposure_diagnostic_snapshot source
JOIN research_asset parent
  ON parent.source_table='backtest_port_beta_comparison_batch'
 AND parent.source_id=source.source_port_beta_batch_id::text
JOIN research_asset child
  ON child.source_table='backtest_port_beta_exposure_diagnostic_snapshot'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'diagnoses'
FROM backtest_port_beta_factor_attribution_snapshot source
JOIN research_asset parent
  ON parent.source_table='backtest_port_beta_exposure_diagnostic_snapshot'
 AND parent.source_id=source.source_exposure_diagnostic_id::text
JOIN research_asset child
  ON child.source_table='backtest_port_beta_factor_attribution_snapshot'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'validated_by'
FROM model_lightgbm_ablation_batch source
JOIN research_asset parent
  ON parent.source_table='backtest_port_beta_factor_attribution_snapshot'
 AND parent.source_id=source.source_factor_attribution_id::text
JOIN research_asset child
  ON child.source_table='model_lightgbm_ablation_batch'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'derived_from'
FROM backtest_port_beta_soft_comparison_batch source
JOIN research_asset parent
  ON parent.source_table='model_lightgbm_ablation_batch'
 AND parent.source_id=source.source_ablation_batch_id::text
JOIN research_asset child
  ON child.source_table='backtest_port_beta_soft_comparison_batch'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'validated_by'
FROM backtest_model_stability_batch source
JOIN research_asset parent
  ON parent.source_table='model_research_run'
 AND parent.source_id=source.source_research_model_run_id::text
JOIN research_asset child
  ON child.source_table='backtest_model_stability_batch'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'validated_by'
FROM model_horizon_stability_batch source
JOIN research_asset parent
  ON parent.source_table='model_research_run'
 AND parent.source_id=source.source_model_run_id::text
JOIN research_asset child
  ON child.source_table='model_horizon_stability_batch'
 AND child.source_id=source.id::text
ON CONFLICT DO NOTHING;

COMMENT ON TABLE research_asset_lineage IS
    'Reference-only lineage between registered research assets. Direction is source evidence to derived evidence.';
