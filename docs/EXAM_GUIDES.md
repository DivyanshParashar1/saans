# Saans illustrated exam guides

Both clients include 22 original diagrams for 18 exam fields. Select the preview to see numbered steps or enlarge a picture. Captions follow the app language. Opening a guide never records a finding. The guide is unavailable while counting breaths. The images are bundled in the APK and in the web application JavaScript, so opening a guide makes no media request.

The pictures are reminders for trained workers. They do not replace the local protocol, clinical training or device instructions. Never delay urgent care to finish a guide. The finger clip and infant tray are examples of specific devices. Check the child's weight, sensor type and approved placement before using an oximeter.

## Reference material

- [NHS England safety alert on appropriate oximeter probes](https://www.england.nhs.uk/2018/12/risk-of-harm-from-inappropriate-placement-of-pulse-oximeter-probes/)
- [WHO Oxygen therapy for children](https://iris.who.int/bitstream/10665/204584/1/9789241549554_eng.pdf#page=59)
- [India NHM IMNCI participant module for health workers](https://nhm.gov.in/images/pdf/programmes/child-health/guidelines/IMNCI-Module-2023-For-health-worker/IMNCI-Participants-Module-Health-Workers-2023.pdf)
- [WHO IMCI training for assessment and classification](https://cdn.who.int/media/docs/default-source/mca-documents/child/imci-integrated-management-of-childhood-illness/imci-in-service-training/imci-in_servicetraining_module_01.pdf)
- [NHS guidance on taking a child’s temperature](https://www.nhs.uk/baby/health/how-to-take-your-babys-temperature/)
- [NSW Health guidance on weighing infants](https://pro.healthykids.nsw.gov.au/wp-content/uploads/2021/08/Accurately-weighing-an-infant.pdf)

## Editing and verification

Edit the bilingual text in `frontend/src/screens/parts/examVisuals.json` and the vector paths in `tools/exam-art.mjs`. Run `node tools/exam-art.mjs` from the repository root to refresh the web SVGs, Android vector drawables and Kotlin guide data. Keep captions meaningful for users who cannot see the picture. Do not include example measurements that a worker might mistake for a reading.

Check both languages on a small screen, expand each guide and verify that no answer gets preselected. Start a breath count and check that the guide disappears. Review device placement and technique with local clinical staff before field use.
