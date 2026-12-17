-- 1. Missed-referral check: the rules said treat or home care, but the MO found severe pneumonia
--    or admitted the child. Every row is a protocol safety miss to review (target: 0).
SELECT recordKey, dt, ageMonths, rules.riskClass AS rules_class, moDiagnosis, disposition,
       followUpOutcome
FROM saans.training_visits
WHERE rules.riskClass IN ('TREAT', 'HOME_CARE')
  AND (moDiagnosis = 'SEVERE_PNEUMONIA' OR disposition = 'ADMITTED' OR followUpOutcome IN ('ADMITTED', 'DIED'))
ORDER BY dt DESC;

-- 2. Extraction accuracy: how often the worker confirmed what the intake agent suggested, per label.
SELECT s.label,
       count(*) AS suggested,
       count_if(s.status = 'CONFIRMED') AS confirmed,
       count_if(s.status = 'DISMISSED') AS dismissed,
       round(100.0 * count_if(s.status = 'CONFIRMED') / count(*), 1) AS confirmed_pct
FROM saans.training_visits
CROSS JOIN UNNEST(suggestions) AS t(s)
GROUP BY s.label
ORDER BY suggested DESC;

-- 3. Class mix by month and district.
SELECT month, district, rules.riskClass AS rules_class, count(*) AS visits
FROM saans.training_visits
GROUP BY month, district, rules.riskClass
ORDER BY month, district, visits DESC;
