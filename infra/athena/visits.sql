-- De-identified training records written by saans.pipeline.deidentify (one JSON object per file).
-- Replace <account> with the AWS account id. Run once in Athena.
CREATE DATABASE IF NOT EXISTS saans;

CREATE EXTERNAL TABLE IF NOT EXISTS saans.training_visits (
  recordVersion int,
  recordKey string,
  childKey string,
  ageMonths int,
  sex string,
  district string,
  month string,
  season string,
  transcript string,
  suggestions array<struct<label:string, value:string, quote:string, status:string>>,
  -- label -> {value, source}, e.g. "breath_rate", "danger_signs.convulsions"
  findings map<string, struct<value:string, source:string>>,
  rules struct<
    riskClass:string,
    firedRules:array<struct<`order`:int, id:string, reasonEn:string, reasonHi:string>>,
    discussWithMo:boolean,
    cautionReason:string,
    rulesVersion:string>,
  assessment struct<
    protocolCondition:string,
    nurseExplanation:string,
    moNote:string,
    familyHi:array<string>,
    careHi:array<string>,
    escalations:array<struct<code:string, reasonEn:string>>,
    modelId:string,
    promptVersion:string,
    fallbackUsed:boolean>,
  moDiagnosis string,
  disposition string,
  followUpOutcome string,
  priorHistory array<struct<riskClass:string, moDiagnosis:string, followUpOutcome:string, ageMonths:int>>
)
PARTITIONED BY (dt string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES ('ignore.malformed.json' = 'true')
LOCATION 's3://saans-data-<account>/training/deidentified/visits/'
TBLPROPERTIES (
  'projection.enabled' = 'true',
  'projection.dt.type' = 'date',
  'projection.dt.format' = 'yyyy-MM-dd',
  'projection.dt.range' = '2026-01-01,NOW',
  'projection.dt.interval' = '1',
  'projection.dt.interval.unit' = 'DAYS',
  'storage.location.template' = 's3://saans-data-<account>/training/deidentified/visits/dt=${dt}/'
);
