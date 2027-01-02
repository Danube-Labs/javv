# Changelog

## [0.10.5](https://github.com/Danube-Labs/javv/compare/v0.10.4...v0.10.5) (2027-01-02)


### Features

* a scanner token has a scope for images, for hosts or for the two ([#1479](https://github.com/Danube-Labs/javv/issues/1479)) ([0ae4d3b](https://github.com/Danube-Labs/javv/commit/0ae4d3b29e19dae8892145333aca3620c8f36952))
* the API gives the findings of the hosts ([#1488](https://github.com/Danube-Labs/javv/issues/1488)) ([fc115ae](https://github.com/Danube-Labs/javv/commit/fc115ae489ad02c1b4bb8ab1d37f7f4176eb0c73)), refs [#1461](https://github.com/Danube-Labs/javv/issues/1461)
* the API gives the findings of the hosts at a past time ([#1489](https://github.com/Danube-Labs/javv/issues/1489)) ([fa4cda6](https://github.com/Danube-Labs/javv/commit/fa4cda6b240ff06a62e846047f1cc76c73a44490)), refs [#1461](https://github.com/Danube-Labs/javv/issues/1461)
* the API gives the list of the hosts ([#1490](https://github.com/Danube-Labs/javv/issues/1490)) ([03ce7aa](https://github.com/Danube-Labs/javv/commit/03ce7aa92cbfc6d238f25ea001c09d86a94504de)), refs [#1461](https://github.com/Danube-Labs/javv/issues/1461)
* the backend takes the hosts of a scan cycle ([#1481](https://github.com/Danube-Labs/javv/issues/1481)) ([361cab9](https://github.com/Danube-Labs/javv/commit/361cab952c4f8bdabbcc88c3de3e913e8bcf63d3))
* the backend takes the scan of a host ([#1480](https://github.com/Danube-Labs/javv/issues/1480)) ([a093fe1](https://github.com/Danube-Labs/javv/commit/a093fe1a05e00f52b902457f31ecb514a44b179a))
* the host findings have their indices and the comparison of a scan ([#1477](https://github.com/Danube-Labs/javv/issues/1477)) ([2c42172](https://github.com/Danube-Labs/javv/commit/2c4217253a72b5b111c5bfc390755e86d42dc930))
* the window for a new token has a choice for images, hosts or the two ([#1484](https://github.com/Danube-Labs/javv/issues/1484)) ([a393973](https://github.com/Danube-Labs/javv/commit/a3939731ad2e919469d7c654324c2055122d4839))


### Bug Fixes

* **deps:** update dependency fastapi to &gt;=0.170,&lt;0.171 ([#1486](https://github.com/Danube-Labs/javv/issues/1486)) ([405c633](https://github.com/Danube-Labs/javv/commit/405c633e3acf4f357afb883996b86cb1b99b47bc))
* **deps:** update dependency zensical to v0.1.9 ([#1485](https://github.com/Danube-Labs/javv/issues/1485)) ([7210dbb](https://github.com/Danube-Labs/javv/commit/7210dbb89d4650b326d84bd0f8ae2c3bb13698e4))

## [0.10.4](https://github.com/Danube-Labs/javv/compare/v0.10.3...v0.10.4) (2026-12-30)


### Bug Fixes

* all clusters asks only for the counts that it shows ([#1454](https://github.com/Danube-Labs/javv/issues/1454)) ([6ed5dae](https://github.com/Danube-Labs/javv/commit/6ed5dae2fdea81a79d8fcdc913f4fd697935a99c)), refs [#903](https://github.com/Danube-Labs/javv/issues/903)
* contributors reads the findings in batches ([#1469](https://github.com/Danube-Labs/javv/issues/1469)) ([093890b](https://github.com/Danube-Labs/javv/commit/093890b4fd1a4d88cffa8cac3e0f25a0045e792b))
* **deps:** update dependency gridstack to v14.1.2 ([#1447](https://github.com/Danube-Labs/javv/issues/1447)) ([c92a459](https://github.com/Danube-Labs/javv/commit/c92a45929d11617f5ab710fa0c4b4999caf9d227))
* **deps:** update dependency mcp to v2.4.1 ([#1473](https://github.com/Danube-Labs/javv/issues/1473)) ([12436cd](https://github.com/Danube-Labs/javv/commit/12436cd34750c32be734a218585cd3f1b85f180f))
* top components takes the sla breached filter ([#1452](https://github.com/Danube-Labs/javv/issues/1452)) ([02226b9](https://github.com/Danube-Labs/javv/commit/02226b9dd27f94b5df3c317a018aaab7c775591a)), refs [#1441](https://github.com/Danube-Labs/javv/issues/1441)

## [0.10.3](https://github.com/Danube-Labs/javv/compare/v0.10.2...v0.10.3) (2026-12-25)


### Features

* a job builds the period rows of the images that wait ([#1434](https://github.com/Danube-Labs/javv/issues/1434)) ([68ac142](https://github.com/Danube-Labs/javv/commit/68ac142e1ecf64a9c4cbf45eb6c24024cab2c335))
* the exports at a past time read the period rows in pages ([#1440](https://github.com/Danube-Labs/javv/issues/1440)) ([60b6ea5](https://github.com/Danube-Labs/javv/commit/60b6ea542acf4100b48e489b57609c4ab80c7808)), refs [#1429](https://github.com/Danube-Labs/javv/issues/1429)
* the findings screen at a past time reads the period rows ([#1438](https://github.com/Danube-Labs/javv/issues/1438)) ([d2746cc](https://github.com/Danube-Labs/javv/commit/d2746cc5080cd761ca1eca0685574b6f58d514c5))
* the ingest writes the period rows of each scan ([#1433](https://github.com/Danube-Labs/javv/issues/1433)) ([440d30e](https://github.com/Danube-Labs/javv/commit/440d30e1cb8088136d698e82ae4261f92c7f6b55)), refs [#1429](https://github.com/Danube-Labs/javv/issues/1429)
* the period index has its mapping and the comparison of a scan ([#1432](https://github.com/Danube-Labs/javv/issues/1432)) ([7f2867b](https://github.com/Danube-Labs/javv/commit/7f2867b70a543cc00c606dbe17120cb581ba123b))
* the trend, the groups and the gone findings read the period rows ([#1439](https://github.com/Danube-Labs/javv/issues/1439)) ([58aa0bf](https://github.com/Danube-Labs/javv/commit/58aa0bfbaaa55f8cba58b1e87fef21cbb99cece6))


### Bug Fixes

* a scheduled VEX export of more than 50 million characters works ([60b6ea5](https://github.com/Danube-Labs/javv/commit/60b6ea542acf4100b48e489b57609c4ab80c7808))
* **deps:** update dependency zensical to v0.1.8 ([#1431](https://github.com/Danube-Labs/javv/issues/1431)) ([b63d9c8](https://github.com/Danube-Labs/javv/commit/b63d9c8094b932dcd17907f7f8ab736c7d0fd8c2))
* the chart publish pushes a chart again when the registry shows it late ([#1423](https://github.com/Danube-Labs/javv/issues/1423)) ([ea3aee1](https://github.com/Danube-Labs/javv/commit/ea3aee165ef5dbb7af248d701b2e503fe08b49be)), refs [#725](https://github.com/Danube-Labs/javv/issues/725)
* the download of an export holds 20 MiB of the file, not the whole file ([60b6ea5](https://github.com/Danube-Labs/javv/commit/60b6ea542acf4100b48e489b57609c4ab80c7808))

## [0.10.2](https://github.com/Danube-Labs/javv/compare/v0.10.1...v0.10.2) (2026-12-22)


### Features

* a dashboard opens on a saved cluster ([#1415](https://github.com/Danube-Labs/javv/issues/1415)) ([aa97a85](https://github.com/Danube-Labs/javv/commit/aa97a85e596c150865b59e9d27c75d69faf3a89b))
* each button and each pressed surface sinks 1px through one shared skin ([#1412](https://github.com/Danube-Labs/javv/issues/1412)) ([37a072a](https://github.com/Danube-Labs/javv/commit/37a072a4059b6f848241d021bfbc8e96dce02928))
* each cluster gets one color in its glyph and in the head of its card ([#1414](https://github.com/Danube-Labs/javv/issues/1414)) ([32c51aa](https://github.com/Danube-Labs/javv/commit/32c51aaa9f033d66866968396b9810112e60660a))
* rows, menu rows and sidebar items sink 1px on a press ([#1417](https://github.com/Danube-Labs/javv/issues/1417)) ([ac96da1](https://github.com/Danube-Labs/javv/commit/ac96da1ff7d867c9af84f61bad4ff5a628e97f72)), closes [#1409](https://github.com/Danube-Labs/javv/issues/1409)
* the backend keeps a copy of a past-time read of present rows for a later read ([#1407](https://github.com/Danube-Labs/javv/issues/1407)) ([1163e2b](https://github.com/Danube-Labs/javv/commit/1163e2bfd52826122e2e2def0d1323691b6dce4c)), closes [#1404](https://github.com/Danube-Labs/javv/issues/1404)
* the data inspector copies the whole response with one button ([#1411](https://github.com/Danube-Labs/javv/issues/1411)) ([9e428f2](https://github.com/Danube-Labs/javv/commit/9e428f23e788cd36de1d92a514ad82045adb27ca))
* the scan chart counts the images of each day and gives the runs in its hover ([#1413](https://github.com/Danube-Labs/javv/issues/1413)) ([62609af](https://github.com/Danube-Labs/javv/commit/62609af387e2bed74c28cc90833ae2496c9c7bfb))


### Bug Fixes

* a past-time read of one image reads that image only ([#1392](https://github.com/Danube-Labs/javv/issues/1392)) ([26314af](https://github.com/Danube-Labs/javv/commit/26314af176f3157a44717a5731b0a0192e7d1b48))
* a past-time read takes its present rows in parts, with the first seen times at one time ([#1402](https://github.com/Danube-Labs/javv/issues/1402)) ([f00ee26](https://github.com/Danube-Labs/javv/commit/f00ee264d926a797f821f7913a4e06dc740b472a)), closes [#1371](https://github.com/Danube-Labs/javv/issues/1371)
* a past-time read with no kept copy and an unknown saved cluster write a log line ([#1422](https://github.com/Danube-Labs/javv/issues/1422)) ([9369d39](https://github.com/Danube-Labs/javv/commit/9369d3934b11238b2364a4fb2459dbbb19661509))
* the backend makes fewer full collections of the garbage collector ([#1393](https://github.com/Danube-Labs/javv/issues/1393)) ([c72b771](https://github.com/Danube-Labs/javv/commit/c72b7713036b77fc402d4beed6e8f8e677dd7fa2))
* the cpu steps of a past-time read give the event loop turns, with no thread ([#1399](https://github.com/Danube-Labs/javv/issues/1399)) ([a8cf572](https://github.com/Danube-Labs/javv/commit/a8cf572d7d900d1a3570dc6671fe75d8b31d874c))
* the dropdown draws its own arrow, so its text and its arrow align ([#1416](https://github.com/Danube-Labs/javv/issues/1416)) ([0682ff1](https://github.com/Danube-Labs/javv/commit/0682ff11591268bf7e7a130e3547d11ee96754a5))
* the end line of a past-time read names its path and the stops of the event loop ([#1388](https://github.com/Danube-Labs/javv/issues/1388)) ([5499704](https://github.com/Danube-Labs/javv/commit/549970464d202978f8e1932ece6dfbed9fa6ea0e))
* the head of a dashboard has no cluster button ([#1421](https://github.com/Danube-Labs/javv/issues/1421)) ([4339ad2](https://github.com/Danube-Labs/javv/commit/4339ad2f0cbfa5ce87083275c71d5afe2c84c690)), closes [#1409](https://github.com/Danube-Labs/javv/issues/1409)
* the image page shows no value actions in its findings table ([#1410](https://github.com/Danube-Labs/javv/issues/1410)) ([d106ca1](https://github.com/Danube-Labs/javv/commit/d106ca1ff44561b1e836915cc19d5bb8e4eed930))
* the scanner switch in a screen head has the same border as the buttons beside it ([#1420](https://github.com/Danube-Labs/javv/issues/1420)) ([c372423](https://github.com/Danube-Labs/javv/commit/c372423fa616f2a164cf932d47c7fb911f81eb72)), closes [#1039](https://github.com/Danube-Labs/javv/issues/1039)
* the sla step of a past-time read does not copy each row ([#1398](https://github.com/Danube-Labs/javv/issues/1398)) ([804a244](https://github.com/Danube-Labs/javv/commit/804a244ba86ccbf348063381b4e864a293bc944e)), closes [#1371](https://github.com/Danube-Labs/javv/issues/1371)

## [0.10.1](https://github.com/Danube-Labs/javv/compare/v0.10.0...v0.10.1) (2026-12-16)


### Bug Fixes

* **deps:** update dependency fastapi to &gt;=0.168,&lt;0.169 ([#1378](https://github.com/Danube-Labs/javv/issues/1378)) ([edc70b8](https://github.com/Danube-Labs/javv/commit/edc70b8a463fff6a43cd20327a892fc7d7d5fd03))
* **deps:** update dependency gridstack to v14.1.1 ([#1379](https://github.com/Danube-Labs/javv/issues/1379)) ([e4b9db8](https://github.com/Danube-Labs/javv/commit/e4b9db824c326107d56da7609b9b05d73e65f110))
* **deps:** update dependency zensical to v0.1.6 ([#1380](https://github.com/Danube-Labs/javv/issues/1380)) ([156472a](https://github.com/Danube-Labs/javv/commit/156472ad9cac9cf925e4f73f5e1b849473a0373b))

## [0.10.0](https://github.com/Danube-Labs/javv/compare/v0.9.15...v0.10.0) (2026-12-11)


### Features

* all clusters of issue 1347: the cluster cards, needs attention and the count ([#1356](https://github.com/Danube-Labs/javv/issues/1356)) ([345a66f](https://github.com/Danube-Labs/javv/commit/345a66fd93212ee4ce54861d071b84b572feccf4)), closes [#1347](https://github.com/Danube-Labs/javv/issues/1347)
* the shell of issue 1347: the slate top bar, the cluster glyph and the sidebar head ([#1355](https://github.com/Danube-Labs/javv/issues/1355)) ([2bb777c](https://github.com/Danube-Labs/javv/commit/2bb777c1eadf35a65800d2b6808714d1abdb9998)), closes [#1347](https://github.com/Danube-Labs/javv/issues/1347)
* the tokens of issue 1347: layered shadows, slate lines, button font, motion tokens ([#1354](https://github.com/Danube-Labs/javv/issues/1354)) ([3f9424d](https://github.com/Danube-Labs/javv/commit/3f9424dc16cbe0a76e34a4a8ab390cf9a771bd72))


### Bug Fixes

* reads at a past time share one rebuild, and a limit caps the rebuilds at one time ([#1342](https://github.com/Danube-Labs/javv/issues/1342)) ([ea7f7cc](https://github.com/Danube-Labs/javv/commit/ea7f7cc0c8ad153e0fcb79c73ec393596f4b1e54)), closes [#1341](https://github.com/Danube-Labs/javv/issues/1341)
* reads of present rows at a past time read the latest scans, not the whole history ([#1348](https://github.com/Danube-Labs/javv/issues/1348)) ([252ee91](https://github.com/Danube-Labs/javv/commit/252ee91eaf383b28df0d6c2456d6a6d546a54666)), closes [#1318](https://github.com/Danube-Labs/javv/issues/1318)
* the exports at a past time read the present rows, not the whole history ([#1351](https://github.com/Danube-Labs/javv/issues/1351)) ([930d95d](https://github.com/Danube-Labs/javv/commit/930d95d81f5c2b5f6680afd3e7963aad7865df51)), closes [#1318](https://github.com/Danube-Labs/javv/issues/1318)
* the quiet text passes aa on the press fill ([#1359](https://github.com/Danube-Labs/javv/issues/1359)) ([c535e43](https://github.com/Danube-Labs/javv/commit/c535e43af7813693ad4c1bf424b20c425dc986dc)), closes [#1353](https://github.com/Danube-Labs/javv/issues/1353)
* the rebuild of a past-time read reads all runs of an image ([#1361](https://github.com/Danube-Labs/javv/issues/1361)) ([0f6d4c6](https://github.com/Danube-Labs/javv/commit/0f6d4c60633ce3cde75147edffb767a5326f2a96)), closes [#1349](https://github.com/Danube-Labs/javv/issues/1349)
* the rebuild of a past-time read sends fewer history searches, several at one time ([#1364](https://github.com/Danube-Labs/javv/issues/1364)) ([1560852](https://github.com/Danube-Labs/javv/commit/1560852c3908e04a7fb080814f491c23f9085273)), closes [#1363](https://github.com/Danube-Labs/javv/issues/1363)
* the scanner switch of all clusters changes the page with motion, not in one frame ([#1366](https://github.com/Danube-Labs/javv/issues/1366)) ([d5288d9](https://github.com/Danube-Labs/javv/commit/d5288d97b639f673d509e310ec5985499d3c3da0))


### Documentation

* the next release is 0.10.0, with the new ui and the faster past-time reads ([#1367](https://github.com/Danube-Labs/javv/issues/1367)) ([da2c35c](https://github.com/Danube-Labs/javv/commit/da2c35cc9623391d3c08dadcb64c0f5979f0c1b9))

## [0.9.15](https://github.com/Danube-Labs/javv/compare/v0.9.14...v0.9.15) (2026-11-26)


### Features

* each read at a past time logs the time of each of its steps ([#1324](https://github.com/Danube-Labs/javv/issues/1324)) ([3de09dd](https://github.com/Danube-Labs/javv/commit/3de09dd56ca60647be48cc7fceaa82d40607edea))
* findings lists the image and the tag in its filters, and the tag gets a column ([#1322](https://github.com/Danube-Labs/javv/issues/1322)) ([ffd1d52](https://github.com/Danube-Labs/javv/commit/ffd1d5217f06896f244e104c9c7c7309df5c4f34))
* the findings facets count the image and the tag, now and at a past time ([#1320](https://github.com/Danube-Labs/javv/issues/1320)) ([abd2afe](https://github.com/Danube-Labs/javv/commit/abd2afea1ada21db71b06528bc1462413a1f34db))


### Bug Fixes

* the tag and assignee lists leave out the empty value, and a long count keeps each list ([#1323](https://github.com/Danube-Labs/javv/issues/1323)) ([c6dcb56](https://github.com/Danube-Labs/javv/commit/c6dcb5699300645ff914f9005da6f2ef57e1fcc8))

## [0.9.14](https://github.com/Danube-Labs/javv/compare/v0.9.13...v0.9.14) (2026-11-25)


### Features

* a new findings strip under scan ingest on findings, images and image detail ([#1304](https://github.com/Danube-Labs/javv/issues/1304)) ([b84c2c2](https://github.com/Danube-Labs/javv/commit/b84c2c24eab004b08b789ed86ffee613c7ee2194))
* a read of the new findings by severity, now and at a past time ([#1303](https://github.com/Danube-Labs/javv/issues/1303)) ([2fde347](https://github.com/Danube-Labs/javv/commit/2fde34735fe6ce028f88003d091edac60829fddc))
* findings take a tag filter and a no tag flag ([#1300](https://github.com/Danube-Labs/javv/issues/1300)) ([5e34f7b](https://github.com/Danube-Labs/javv/commit/5e34f7b8d9658f882c2972a3a4e978559a4267f8))
* findings take a tag filter, and a past time names each image ([#1298](https://github.com/Danube-Labs/javv/issues/1298)) ([3f547c3](https://github.com/Danube-Labs/javv/commit/3f547c37951f56c6e34952684f5548893a25df4e))
* the new findings strip as a dashboard panel, with panel filters and the scanner switch ([#1305](https://github.com/Danube-Labs/javv/issues/1305)) ([56d0ec6](https://github.com/Danube-Labs/javv/commit/56d0ec6d16162147502b265936da3602226e0d52)), closes [#1292](https://github.com/Danube-Labs/javv/issues/1292)
* the scan ingest panel of a dashboard takes the scan filters and the scanner setting ([#1308](https://github.com/Danube-Labs/javv/issues/1308)) ([94afa55](https://github.com/Danube-Labs/javv/commit/94afa555dd9e662c22ef34216947a07cd11cbaab)), closes [#1293](https://github.com/Danube-Labs/javv/issues/1293)
* the scan ingest strip follows the scan filters of its screen ([#1307](https://github.com/Danube-Labs/javv/issues/1307)) ([1c3ce35](https://github.com/Danube-Labs/javv/commit/1c3ce35f7e6f2a09abf445dabb2a7f2cbc340cab))
* the scans trend takes the filters of a scan record, now and at a past time ([#1306](https://github.com/Danube-Labs/javv/issues/1306)) ([cb99752](https://github.com/Danube-Labs/javv/commit/cb99752fd994d201a0f22a10fa6b3d8e11970906)), closes [#1293](https://github.com/Danube-Labs/javv/issues/1293)


### Bug Fixes

* an exact range that ends now starts at its from time ([#1314](https://github.com/Danube-Labs/javv/issues/1314)) ([4dd446c](https://github.com/Danube-Labs/javv/commit/4dd446cca686c5e0106d64ad4f1240b552dec751))
* an image name with a tag and a digest keeps its tag ([#1297](https://github.com/Danube-Labs/javv/issues/1297)) ([377ba19](https://github.com/Danube-Labs/javv/commit/377ba199aab76511b7f6cc942874c24641fa1f84))
* exact ranges of 2 days or less on the trend reads, and new in range stops at now ([#1311](https://github.com/Danube-Labs/javv/issues/1311)) ([9949439](https://github.com/Danube-Labs/javv/commit/99494393ac82faa8f513fca43840b5be591e229d))
* the frontend sends the exact range of 2 days or less, on the clock of the backend ([#1312](https://github.com/Danube-Labs/javv/issues/1312)) ([cc16a40](https://github.com/Danube-Labs/javv/commit/cc16a400996a63e63f92b4d95fd032d114cbde21))
* the strip hovers name their unit, and the band of strips no longer clips ([#1295](https://github.com/Danube-Labs/javv/issues/1295)) ([85d1a5c](https://github.com/Danube-Labs/javv/commit/85d1a5cab76bbf4299b06fa550db53472d29656d))

## [0.9.13](https://github.com/Danube-Labs/javv/compare/v0.9.12...v0.9.13) (2026-11-23)


### Features

* the frontend image, ci and the dev setup run node 26, with vitest 5 (issue 1283) ([#1285](https://github.com/Danube-Labs/javv/issues/1285)) ([08e4a0d](https://github.com/Danube-Labs/javv/commit/08e4a0dcd44aaf76276bc8fe4728b113e82ff83e))

## [0.9.12](https://github.com/Danube-Labs/javv/compare/v0.9.11...v0.9.12) (2026-11-21)


### Features

* the browser logs each violation of the policy as a warning (issue 1275) ([#1277](https://github.com/Danube-Labs/javv/issues/1277)) ([d0369ad](https://github.com/Danube-Labs/javv/commit/d0369ad8124da6c70a0ad5f86aa58cf36edb9f7a))
* the dev server sends the policy of the frontend server (issue 1275) ([#1278](https://github.com/Danube-Labs/javv/issues/1278)) ([cb95b1e](https://github.com/Danube-Labs/javv/commit/cb95b1e62073a89650c866641fed4e9a41e3c704))


### Bug Fixes

* a browser that leaves mid-request is not a backend failure (issue 1275) ([#1279](https://github.com/Danube-Labs/javv/issues/1279)) ([d4febf8](https://github.com/Danube-Labs/javv/commit/d4febf89a80152fc72d97f412bedec230ba8ba35))
* chart tooltips are dom nodes, so the csp keeps their dots (issue 1272) ([#1273](https://github.com/Danube-Labs/javv/issues/1273)) ([dc2defd](https://github.com/Danube-Labs/javv/commit/dc2defd0ca20ee774637fb97d2951352c14f7e85))
* review round 1 of the chart tooltips and the e2e policy guard (issue 1275) ([#1276](https://github.com/Danube-Labs/javv/issues/1276)) ([c8c96c9](https://github.com/Danube-Labs/javv/commit/c8c96c93b89592acf711f0be7cfac5413a5c9660))
* the backend and scanner images run python 3.14 (issue 1263) ([#1269](https://github.com/Danube-Labs/javv/issues/1269)) ([26d5ce6](https://github.com/Danube-Labs/javv/commit/26d5ce64712d2dc11bb543970bd8982a253d7f89))
* the images leave out the package managers of their base images (issue 1263) ([#1265](https://github.com/Danube-Labs/javv/issues/1265)) ([b3cf8e8](https://github.com/Danube-Labs/javv/commit/b3cf8e8112766568e6d6c62539a5b8c62e52b627))
* the python images run on python:3.12-alpine (issue 1263) ([#1267](https://github.com/Danube-Labs/javv/issues/1267)) ([9bf1ed9](https://github.com/Danube-Labs/javv/commit/9bf1ed93b3659e48d508d871fc2c64745a772f6b))

## [0.9.11](https://github.com/Danube-Labs/javv/compare/v0.9.10...v0.9.11) (2026-11-19)


### Features

* the text of the app in strict STE, slices s1 to s5 (issue 1247) ([#1255](https://github.com/Danube-Labs/javv/issues/1255)) ([66df15a](https://github.com/Danube-Labs/javv/commit/66df15a28354d24101146795e4b2a754a50a92db))


### Bug Fixes

* one page load before sign-in, a typed test fixture, and why uv builds again (issue 1246) ([#1259](https://github.com/Danube-Labs/javv/issues/1259)) ([56d3d3a](https://github.com/Danube-Labs/javv/commit/56d3d3af8e36aedabc2b6154fb568e066004bec5))

## [0.9.10](https://github.com/Danube-Labs/javv/compare/v0.9.9...v0.9.10) (2026-11-17)


### Features

* ingest and the findings read carry the files of a finding ([#1198](https://github.com/Danube-Labs/javv/issues/1198)) ([b436fab](https://github.com/Danube-Labs/javv/commit/b436fab5de657cb20310ab042768a415e632a832))
* the app calls the ID of a finding a vulnerability (issue 1224) ([#1228](https://github.com/Danube-Labs/javv/issues/1228)) ([10a5a91](https://github.com/Danube-Labs/javv/commit/10a5a91aae3471632620342d390c5df7014869a6))
* the card text and the package menu of the finding page (issue 1205, issue 1227) ([#1226](https://github.com/Danube-Labs/javv/issues/1226)) ([b220264](https://github.com/Danube-Labs/javv/commit/b220264091f16c283384e77972ba3e0b76a78aad))
* the finding page and the image page show the files of a finding ([#1203](https://github.com/Danube-Labs/javv/issues/1203)) ([8e598e4](https://github.com/Danube-Labs/javv/commit/8e598e46b88eb5071e31c3520e321c840aa98638))
* the findings exports carry the paths of a finding (issue 1245) ([#1250](https://github.com/Danube-Labs/javv/issues/1250)) ([8b1eeef](https://github.com/Danube-Labs/javv/commit/8b1eeefccfe3bc31cca8a238c176ff3ace986d56))
* the four popovers get clean edges and a genie open motion from their arrow (issue 1240) ([#1241](https://github.com/Danube-Labs/javv/issues/1241)) ([72dd76e](https://github.com/Danube-Labs/javv/commit/72dd76e405ca0465a3ab5c0745e3da18c2252e7c))
* the head row and the triage cell of the finding page (issue 1205) ([#1225](https://github.com/Danube-Labs/javv/issues/1225)) ([fb50cc8](https://github.com/Danube-Labs/javv/commit/fb50cc85cf320dda2f869a1d5c0a1190ef658072))
* the mcp tools call the ID of a finding a vulnerability (issue 1224) ([#1230](https://github.com/Danube-Labs/javv/issues/1230)) ([a21e108](https://github.com/Danube-Labs/javv/commit/a21e108b3f8abbcfbc3783d41c6414be419bc9fe))
* the nomad and docker scans send the file paths of a finding (issue 1199) ([#1235](https://github.com/Danube-Labs/javv/issues/1235)) ([29c96e7](https://github.com/Danube-Labs/javv/commit/29c96e73c6359f329764161430ea18d31f6033df))
* the overview chart vulnerabilities over time is a dashboard panel ([#1178](https://github.com/Danube-Labs/javv/issues/1178)) ([9c70816](https://github.com/Danube-Labs/javv/commit/9c70816b66b5d9d033cb6872fc38518031a6d235))
* the paths column on the findings list (issue 1205) ([#1219](https://github.com/Danube-Labs/javv/issues/1219)) ([9ad86a2](https://github.com/Danube-Labs/javv/commit/9ad86a223ebb73edba27758327ab717a5f192069))
* the paths text of an os package and the notes in the table heads (issue 1205) ([#1218](https://github.com/Danube-Labs/javv/issues/1218)) ([bfafad6](https://github.com/Danube-Labs/javv/commit/bfafad67d2a0fc4fb9e8883448c0b1ee47dfbc9a))
* the scanner sends the files of a finding ([#1200](https://github.com/Danube-Labs/javv/issues/1200)) ([8b7acf1](https://github.com/Danube-Labs/javv/commit/8b7acf1c04939781cc96bdf58138eb9843190f42))
* top cves is a dashboard panel on a ranked read, with the mcp tool top_cves ([#1179](https://github.com/Danube-Labs/javv/issues/1179)) ([aaa2973](https://github.com/Danube-Labs/javv/commit/aaa2973b9a95629e7f73e2077b0c5350b71a668b))


### Bug Fixes

* a long package name stays in the head band of the finding page (issue 1229) ([#1232](https://github.com/Danube-Labs/javv/issues/1232)) ([38c864d](https://github.com/Danube-Labs/javv/commit/38c864d27fe68edff9f008f47a1dc68ca22fc83d))
* a long value stays in the evidence card of the finding page (issue 1231) ([#1233](https://github.com/Danube-Labs/javv/issues/1233)) ([0586a00](https://github.com/Danube-Labs/javv/commit/0586a003b097cafd0725733322b30876002cb27a))
* filter labels in one style, reduced motion on seven controls, one empty text for the strips (issue 1245) ([#1249](https://github.com/Danube-Labs/javv/issues/1249)) ([f575a78](https://github.com/Danube-Labs/javv/commit/f575a78ab35b0b8d636fa8288b483e75cd483cfd))
* the clock drift tests run without a sync, so uv fetches nothing at +90 days ([#1183](https://github.com/Danube-Labs/javv/issues/1183)) ([3432fc9](https://github.com/Danube-Labs/javv/commit/3432fc983c26ad957c232ba69f93767ceabebfaa))
* the docker scan names the image in its paths warning, and a test holds the label rule ([#1237](https://github.com/Danube-Labs/javv/issues/1237)) ([23b3517](https://github.com/Danube-Labs/javv/commit/23b35178652b9edb212d5e70d41be5045ebf104f))
* the final stage of each image upgrades its os packages ([#1173](https://github.com/Danube-Labs/javv/issues/1173)) ([b608a81](https://github.com/Danube-Labs/javv/commit/b608a8177a95fe320d6bcbf799a55c96d775f10a)), closes [#1172](https://github.com/Danube-Labs/javv/issues/1172)
* the finding page keeps its evidence in the card at 1280 px and reads each version ([#1238](https://github.com/Danube-Labs/javv/issues/1238)) ([16f4298](https://github.com/Danube-Labs/javv/commit/16f4298d5bc13ff46ed2da60da16357cc6bace2c))
* the risk-accept window says what a decision covers, in plain words (issue 1245) ([#1248](https://github.com/Danube-Labs/javv/issues/1248)) ([190e24f](https://github.com/Danube-Labs/javv/commit/190e24f445c24596f099d6b83bae0da9df58067c))
* the video spotlight goes at the click, stays at most 2.5 s, and goes around its control (issue 1220) ([#1242](https://github.com/Danube-Labs/javv/issues/1242)) ([06b6aed](https://github.com/Danube-Labs/javv/commit/06b6aed57a767f14f4aabf16c389e31d8a42b793))

## [0.9.9](https://github.com/Danube-Labs/javv/compare/v0.9.8...v0.9.9) (2026-11-09)


### Features

* one close button in the kit, used by every close site ([#1149](https://github.com/Danube-Labs/javv/issues/1149)) ([36987fd](https://github.com/Danube-Labs/javv/commit/36987fdd4e49866bca244f0272c5c3c28f011253))
* the guide gets five sections and addresses the reader as you ([#1166](https://github.com/Danube-Labs/javv/issues/1166)) ([a4c49a5](https://github.com/Danube-Labs/javv/commit/a4c49a5ffb909fa96fa3904808ec75598a966876))
* the image page has one band of three columns, and findings gets a digest filter ([#1150](https://github.com/Danube-Labs/javv/issues/1150)) ([ea57443](https://github.com/Danube-Labs/javv/commit/ea57443130f68c693e6f32ea25e53c88a22d5437))


### Bug Fixes

* plain words that are true for kubernetes, nomad and docker ([#1160](https://github.com/Danube-Labs/javv/issues/1160)) ([6171e89](https://github.com/Danube-Labs/javv/commit/6171e8939b6371f08a69aded3500f2480dedf1f1))
* the export window says what runs, with no off-peak window ([#1144](https://github.com/Danube-Labs/javv/issues/1144)) ([afb46a4](https://github.com/Danube-Labs/javv/commit/afb46a4ba5468c48a64dca2068645254a8fbe21b))
* the namespace boxes wear the kit box, and wide-box hints stop at 75 characters ([#1148](https://github.com/Danube-Labs/javv/issues/1148)) ([0c42af7](https://github.com/Danube-Labs/javv/commit/0c42af7d19401034f0d7e2f585ec17d78b5ade04))
* the push scripts name http:// and https:// for a backend url with no scheme ([#1165](https://github.com/Danube-Labs/javv/issues/1165)) ([05b2911](https://github.com/Danube-Labs/javv/commit/05b29119ddab1af5ce55b01eb46a096588361f0f))
* the settings text says create, organization and plain words ([#1145](https://github.com/Danube-Labs/javv/issues/1145)) ([c05e9b6](https://github.com/Danube-Labs/javv/commit/c05e9b60ecd78a307a75045664b7408decf90165))
* the slate accent marks first place, sla met and the activity charts ([#1147](https://github.com/Danube-Labs/javv/issues/1147)) ([957f8ed](https://github.com/Danube-Labs/javv/commit/957f8ed7a6166a8143be673b07f74898c17ccfe2))
* the verb is delete, and a saved view asks before it is deleted ([#1151](https://github.com/Danube-Labs/javv/issues/1151)) ([ed0fca5](https://github.com/Danube-Labs/javv/commit/ed0fca594ae29c741cae84544960a3c1272e8878))
* the videos of use javv show the words of the app again ([#1167](https://github.com/Danube-Labs/javv/issues/1167)) ([7cc58b9](https://github.com/Danube-Labs/javv/commit/7cc58b93c2a1f63437ab6ff368f4675d8dd93bc6))
* the words about the two scanners say what all scanners counts ([#1146](https://github.com/Danube-Labs/javv/issues/1146)) ([1ab378d](https://github.com/Danube-Labs/javv/commit/1ab378d924623f2d6e80c7fda54d84df4642b43c))

## [0.9.8](https://github.com/Danube-Labs/javv/compare/v0.9.7...v0.9.8) (2026-11-07)


### Bug Fixes

* a window has no border line, and the token window puts copy next to the token ([#1130](https://github.com/Danube-Labs/javv/issues/1130)) ([c601ff3](https://github.com/Danube-Labs/javv/commit/c601ff3c267480216a3cb23249490a4ce8dc6ae3))
* the images csv has one set of severity columns for each scanner ([#1128](https://github.com/Danube-Labs/javv/issues/1128)) ([caa835b](https://github.com/Danube-Labs/javv/commit/caa835be26fd615de276edf69dd406b030d73b7b))
* the roles table is flush in its card, as the other settings tables ([#1131](https://github.com/Danube-Labs/javv/issues/1131)) ([7cef554](https://github.com/Danube-Labs/javv/commit/7cef554833297b10bc4222b53335bac0619593dd))
* the scope strip above each settings page is a white card ([#1133](https://github.com/Danube-Labs/javv/issues/1133)) ([5599ba0](https://github.com/Danube-Labs/javv/commit/5599ba053892c70a3c92b81ea4f9caf02537abc0))
* the section menu takes the kit hover and press fills, and keeps the press on the selected row ([#1132](https://github.com/Danube-Labs/javv/issues/1132)) ([ec5afe7](https://github.com/Danube-Labs/javv/commit/ec5afe7736e5dbfafb8829a0d412ca172ae629d3))

## [0.9.7](https://github.com/Danube-Labs/javv/compare/v0.9.6...v0.9.7) (2026-11-07)


### Bug Fixes

* each mcp tool refuses an argument that it does not take (issue 1111) ([#1117](https://github.com/Danube-Labs/javv/issues/1117)) ([adeb723](https://github.com/Danube-Labs/javv/commit/adeb723be9e9b446022ab61bbbcabdd2cfe767d1))
* mcp tool texts tell a closed cursor and the values of each tool (issue 1112) ([#1118](https://github.com/Danube-Labs/javv/issues/1118)) ([8e3fb5e](https://github.com/Danube-Labs/javv/commit/8e3fb5eaf89deffbbc73b16e5504c75a16e72526))
* one row of an mcp answer always goes out, also over the cap (issue 1114) ([#1120](https://github.com/Danube-Labs/javv/issues/1120)) ([8113710](https://github.com/Danube-Labs/javv/commit/8113710e9661436cde39f2a838f810c224c8e8f6))
* the mcp 429 tells the limit and the wait, docs give a lowest useful limit (issue 1113) ([#1119](https://github.com/Danube-Labs/javv/issues/1119)) ([752e4cd](https://github.com/Danube-Labs/javv/commit/752e4cd02aedbb5640f900149ff0c0ba546513ee))
* the mcp token table fits its card at 1366, 1440 and 1920 px (issue 1115) ([#1121](https://github.com/Danube-Labs/javv/issues/1121)) ([b0ac53c](https://github.com/Danube-Labs/javv/commit/b0ac53ceefc64343ea81dc0640cdacb1d33e6eb0))

## [0.9.6](https://github.com/Danube-Labs/javv/compare/v0.9.5...v0.9.6) (2026-11-06)


### Features

* admin routes and store for MCP tokens (issue 1096 step 1) ([#1099](https://github.com/Danube-Labs/javv/issues/1099)) ([3ce6dc1](https://github.com/Danube-Labs/javv/commit/3ce6dc13865cc995fa42b685a712d26ab6b9222b))
* guide section and docs page for ai agents (issue 1096 step 5) ([#1103](https://github.com/Danube-Labs/javv/issues/1103)) ([10b9c6c](https://github.com/Danube-Labs/javv/commit/10b9c6c76063f7f5b245c017af05fd023245e14e))
* mcp endpoint with its token gate and 20 read tools (issue 1096 step 2) ([#1100](https://github.com/Danube-Labs/javv/issues/1100)) ([d4bfb48](https://github.com/Danube-Labs/javv/commit/d4bfb48689e7c26fe763524144ee5629fc9fe83d))
* mcp write tools for triage and decisions (issue 1096 step 3) ([#1101](https://github.com/Danube-Labs/javv/issues/1101)) ([e81b7ff](https://github.com/Danube-Labs/javv/commit/e81b7ff00037cd2316cb15fdd928645eff0399b8))
* settings section ai agents (mcp) (issue 1096 step 4) ([#1102](https://github.com/Danube-Labs/javv/issues/1102)) ([2858eaa](https://github.com/Danube-Labs/javv/commit/2858eaa93a21ae5a0260fa916d536dc66f1090d0))


### Bug Fixes

* add panel puts the new panel under the others ([#1091](https://github.com/Danube-Labs/javv/issues/1091)) ([6018365](https://github.com/Danube-Labs/javv/commit/6018365451157abf49ec0e2c3e4dc78f2479fa0f)), closes [#1090](https://github.com/Danube-Labs/javv/issues/1090)

## [0.9.5](https://github.com/Danube-Labs/javv/compare/v0.9.4...v0.9.5) (2026-11-03)


### Features

* a riskiest images panel takes findings filters ([#1082](https://github.com/Danube-Labs/javv/issues/1082)) ([7368267](https://github.com/Danube-Labs/javv/commit/7368267bd04ca77da65e171a29c487ad4f96a156)), closes [#1063](https://github.com/Danube-Labs/javv/issues/1063)
* a triage activity panel takes audit log filters ([#1083](https://github.com/Danube-Labs/javv/issues/1083)) ([39d73cf](https://github.com/Danube-Labs/javv/commit/39d73cfacd9a2d3b09cb6103b293ae682171080d))
* dashboard panels read with their own filters and show them in a corner button ([#1068](https://github.com/Danube-Labs/javv/issues/1068)) ([22a5b5b](https://github.com/Danube-Labs/javv/commit/22a5b5b2789f5fde330479dcca2f2d2c535be935))
* dashboard panels store findings filters, and facets count under all filters ([#1065](https://github.com/Danube-Labs/javv/issues/1065)) ([11eda1f](https://github.com/Danube-Labs/javv/commit/11eda1f6b15ad7c799c0190e1dc0875cafeb4d3e)), closes [#999](https://github.com/Danube-Labs/javv/issues/999)
* the audit log and approvals filters find a user or approver past the top 32 ([#1073](https://github.com/Danube-Labs/javv/issues/1073)) ([b8cd6da](https://github.com/Danube-Labs/javv/commit/b8cd6dad9995ca5eb54a2c910be1461e274b01fa))
* the filter menu finds a value past the top 32 ([#1072](https://github.com/Danube-Labs/javv/issues/1072)) ([b1dae43](https://github.com/Danube-Labs/javv/commit/b1dae4333da53aab44c36a9c7fddc61866682fe4)), closes [#1064](https://github.com/Danube-Labs/javv/issues/1064)
* the panel settings set the findings filters of a panel ([#1071](https://github.com/Danube-Labs/javv/issues/1071)) ([bfe583a](https://github.com/Danube-Labs/javv/commit/bfe583a62dcf130601cf28caf008bc54e90998ac))


### Bug Fixes

* **deps:** update dependency fastapi to &gt;=0.162,&lt;0.163 ([#1078](https://github.com/Danube-Labs/javv/issues/1078)) ([38993fd](https://github.com/Danube-Labs/javv/commit/38993fd189505dec952dd38c32fad91d44a5e138))
* **deps:** update dependency zensical to v0.0.74 ([#1069](https://github.com/Danube-Labs/javv/issues/1069)) ([dae3ac2](https://github.com/Danube-Labs/javv/commit/dae3ac2b19f2b2aade957b9e6f99a8ed6d001f90))
* ingest counts findings, not the entries of the scanner report ([#1080](https://github.com/Danube-Labs/javv/issues/1080)) ([25612c9](https://github.com/Danube-Labs/javv/commit/25612c9b44a002d483ede681c3cbd8a8b9f8379d))

## [0.9.4](https://github.com/Danube-Labs/javv/compare/v0.9.3...v0.9.4) (2026-10-30)


### Features

* kit search box, small pager dropdown and a lint rule against raw form fields ([#1059](https://github.com/Danube-Labs/javv/issues/1059)) ([967580f](https://github.com/Danube-Labs/javv/commit/967580f48b282858e947c9b1b7691c9b234f7b40))
* release notes with a What's new section, and an STE check for them and the docs pages ([#1062](https://github.com/Danube-Labs/javv/issues/1062)) ([c3ee84b](https://github.com/Danube-Labs/javv/commit/c3ee84bfb315a603ab47c59e3183f9e54c55eb9c)), closes [#1061](https://github.com/Danube-Labs/javv/issues/1061)


### Bug Fixes

* a dashboard panel holds only the cells of its top row ([#1046](https://github.com/Danube-Labs/javv/issues/1046)) ([4007ff7](https://github.com/Danube-Labs/javv/commit/4007ff7c68f136cf7cb8cb7040116aac3189c364)), closes [#1045](https://github.com/Danube-Labs/javv/issues/1045)
* dashboard panels take the height of their content, on the read page and in edit mode ([#1048](https://github.com/Danube-Labs/javv/issues/1048)) ([7713485](https://github.com/Danube-Labs/javv/commit/7713485a8cb33e459a153809fa713da1c91c7dfa)), closes [#1045](https://github.com/Danube-Labs/javv/issues/1045)
* every window box uses the one kit text box and dropdown style ([#1052](https://github.com/Danube-Labs/javv/issues/1052)) ([4e48cb2](https://github.com/Danube-Labs/javv/commit/4e48cb25122b01b02e65444b67c4618111e240ea)), closes [#1050](https://github.com/Danube-Labs/javv/issues/1050)
* every window head takes the dark blue band of the table heads ([#1051](https://github.com/Danube-Labs/javv/issues/1051)) ([61100b1](https://github.com/Danube-Labs/javv/commit/61100b13e5d82d31afb8cfcde493dd3f76ae4ce6)), closes [#1049](https://github.com/Danube-Labs/javv/issues/1049)
* the kit box and one search box outside the windows, and one pair of window footer buttons ([#1054](https://github.com/Danube-Labs/javv/issues/1054)) ([d912a74](https://github.com/Danube-Labs/javv/commit/d912a74abc829dbc26ab6a189b784136e66416de))

## [0.9.3](https://github.com/Danube-Labs/javv/compare/v0.9.2...v0.9.3) (2026-10-29)


### Bug Fixes

* role names in words, and one height with a 1px edge in every screen head ([#1041](https://github.com/Danube-Labs/javv/issues/1041)) ([5feec35](https://github.com/Danube-Labs/javv/commit/5feec35964fbbd8639df2db0de04e546019a05d8))

## [0.9.2](https://github.com/Danube-Labs/javv/compare/v0.9.1...v0.9.2) (2026-10-29)


### Bug Fixes

* a saved card opens its item from anywhere, and its hover keeps the card white ([#1037](https://github.com/Danube-Labs/javv/issues/1037)) ([b88e27a](https://github.com/Danube-Labs/javv/commit/b88e27a8aa05e9f4c0280fdd8a3dd1ab882095f7))
* **deps:** update dependency zensical to v0.0.73 ([#1035](https://github.com/Danube-Labs/javv/issues/1035)) ([dec7852](https://github.com/Danube-Labs/javv/commit/dec78521a1d0d635d3dfec1234afdb164417da3d))

## [0.9.1](https://github.com/Danube-Labs/javv/compare/v0.9.0...v0.9.1) (2026-10-27)


### Bug Fixes

* at a past time, a kev finding gets the kev sla deadline ([#1026](https://github.com/Danube-Labs/javv/issues/1026)) ([e5c5b55](https://github.com/Danube-Labs/javv/commit/e5c5b55d083fe1a4dfc68d4f02d072c241259cb8))
* each segmented control has a name for screen readers ([#1029](https://github.com/Danube-Labs/javv/issues/1029)) ([be6a7c6](https://github.com/Danube-Labs/javv/commit/be6a7c6775249bc62607f74351ac6584082ff322))

## [0.9.0](https://github.com/Danube-Labs/javv/compare/v0.8.9...v0.9.0) (2026-10-26)

This release has no code changes after 0.8.9. It marks the changes of [0.8.9](https://github.com/Danube-Labs/javv/releases/tag/v0.8.9) as a minor release: composable dashboards, the Roles card and the `can_export` permission. The notes of 0.8.9 list each change.


### Documentation

* the memory bank after release 0.8.9, and release 0.9.0 marks its changes ([#1014](https://github.com/Danube-Labs/javv/issues/1014)) ([425982a](https://github.com/Danube-Labs/javv/commit/425982adcab3fc5791b9845b233e850bea046704))

## [0.8.9](https://github.com/Danube-Labs/javv/compare/v0.8.8...v0.8.9) (2026-10-26)


### Features

* a catalog of dashboard panels, and each panel can get its own data ([#996](https://github.com/Danube-Labs/javv/issues/996)) ([0553f29](https://github.com/Danube-Labs/javv/commit/0553f2938b6ad878f6a495a6056405fc92e07240))
* dashboard files, an NDJSON export and an import with a result for each line ([#1002](https://github.com/Danube-Labs/javv/issues/1002)) ([7c9f896](https://github.com/Danube-Labs/javv/commit/7c9f896cae870f01801fae267445ccd6ef531d3f))
* edit a dashboard, add panels from the catalog, and share or remove it ([#1010](https://github.com/Danube-Labs/javv/issues/1010)) ([4c4625d](https://github.com/Danube-Labs/javv/commit/4c4625d5a4370df04fe846c3785ca76d6fc2512c))
* export controls stay visible but disabled, with the reason, for a role without can_export ([#995](https://github.com/Danube-Labs/javv/issues/995)) ([230ac3b](https://github.com/Danube-Labs/javv/commit/230ac3b782d4491457fb904b0d36a7aaa1375c4f))
* owners read the role names they can share a dashboard with ([#1007](https://github.com/Danube-Labs/javv/issues/1007)) ([e8f6267](https://github.com/Danube-Labs/javv/commit/e8f62672561a65a0ecad233ddb82463ec7a6256a))
* saved dashboards with sharing, revisions and the can_edit_dashboards permission ([#1001](https://github.com/Danube-Labs/javv/issues/1001)) ([7a2489e](https://github.com/Danube-Labs/javv/commit/7a2489e7403e703203b86fbd5c9886f8b842379a))
* the dashboards list and read page, with export and import of dashboard files ([#1003](https://github.com/Danube-Labs/javv/issues/1003)) ([78eb979](https://github.com/Danube-Labs/javv/commit/78eb9796e2cb0411471ba2f1a6ff915e8ce2d4ab))
* the export files need the can_export permission ([#994](https://github.com/Danube-Labs/javv/issues/994)) ([268e778](https://github.com/Danube-Labs/javv/commit/268e77854c7b514a9a1079d683763f9470725897))
* the roles card is a table of each permission and the roles that have it ([#993](https://github.com/Danube-Labs/javv/issues/993)) ([9713f1a](https://github.com/Danube-Labs/javv/commit/9713f1af1ea5bb57172f0bc8e4d3637d0722bac0)), closes [#990](https://github.com/Danube-Labs/javv/issues/990)
* the roles route lists each permission with a name and what it allows ([#991](https://github.com/Danube-Labs/javv/issues/991)) ([651ba95](https://github.com/Danube-Labs/javv/commit/651ba95a75b31570df8c6eff20cbb7631acd0f20)), closes [#990](https://github.com/Danube-Labs/javv/issues/990)


### Bug Fixes

* dashboard sharing refuses a role name that no role has ([#1008](https://github.com/Danube-Labs/javv/issues/1008)) ([3f98e68](https://github.com/Danube-Labs/javv/commit/3f98e68f407a00ca61b7a411634b6389510e23ba))

## [0.8.8](https://github.com/Danube-Labs/javv/compare/v0.8.7...v0.8.8) (2026-10-23)


### Bug Fixes

* a value of a fixed filter list with no rows shows 0 ([#982](https://github.com/Danube-Labs/javv/issues/982)) ([da320d3](https://github.com/Danube-Labs/javv/commit/da320d390066d0551e7d4350966773c48711efee))
* findings names refused filters and keeps assignee and unassigned apart ([#977](https://github.com/Danube-Labs/javv/issues/977)) ([5c75987](https://github.com/Danube-Labs/javv/commit/5c759870769c3dc50a67669420b5bb4c177a6ee5)), closes [#975](https://github.com/Danube-Labs/javv/issues/975)
* the audit log counts each of its actions ([#985](https://github.com/Danube-Labs/javv/issues/985)) ([7d580bd](https://github.com/Danube-Labs/javv/commit/7d580bd6c1b9ea327d69b62bc7020216f20ede64)), closes [#983](https://github.com/Danube-Labs/javv/issues/983)
* the backend refuses a decision expiry that has passed, and a rotation of a dead token ([#986](https://github.com/Danube-Labs/javv/issues/986)) ([c95c371](https://github.com/Danube-Labs/javv/commit/c95c3719849622898a06fe823a1d53a10a201a44)), closes [#984](https://github.com/Danube-Labs/javv/issues/984)
* the screens take no expiry that has passed, rotate only live tokens, and end a range today ([#987](https://github.com/Danube-Labs/javv/issues/987)) ([1e94051](https://github.com/Danube-Labs/javv/commit/1e9405109b2ea57ec1408fa8eb3e162fe246f285))
* the unassigned count leaves out the assignee values that its click clears ([#981](https://github.com/Danube-Labs/javv/issues/981)) ([69165ca](https://github.com/Danube-Labs/javv/commit/69165ca78dec3d3e514e7fc752cad12b5fa0db48))

## [0.8.7](https://github.com/Danube-Labs/javv/compare/v0.8.6...v0.8.7) (2026-10-23)


### Features

* findings image, cve and package filters take several typed values ([#957](https://github.com/Danube-Labs/javv/issues/957)) ([190f538](https://github.com/Danube-Labs/javv/commit/190f5381ad5a522d9a142e9a811e7f767174c5a5))
* findings namespace, package type and assignee filters take several values ([#956](https://github.com/Danube-Labs/javv/issues/956)) ([de9f942](https://github.com/Danube-Labs/javv/commit/de9f942ed3a502e5ba2db2f6fdb5307ae43b5410))
* six findings filters take several values in the api ([#953](https://github.com/Danube-Labs/javv/issues/953)) ([a003b62](https://github.com/Danube-Labs/javv/commit/a003b62814e49f942dc4aa009ed6f68ff0880df8))
* the audit log and approvals filters take several values in the api ([#960](https://github.com/Danube-Labs/javv/issues/960)) ([3886f70](https://github.com/Danube-Labs/javv/commit/3886f70683637f9e2bae587d69cf747b513fa56d))
* the audit log and approvals screens take several values per filter ([#963](https://github.com/Danube-Labs/javv/issues/963)) ([3df0424](https://github.com/Danube-Labs/javv/commit/3df042449bffa5d0f71c0425ee96e0e4f601ae3b))
* the images filters accept several namespaces, images and tags ([#951](https://github.com/Danube-Labs/javv/issues/951)) ([5a96102](https://github.com/Danube-Labs/javv/commit/5a96102abfa8c623e14e2270d50e6d32e2865259))


### Bug Fixes

* a new username is lower case only, and sign-in accepts any case ([#966](https://github.com/Danube-Labs/javv/issues/966)) ([b5c46f6](https://github.com/Danube-Labs/javv/commit/b5c46f6f589c43a0b97c81325333be9d0e71866d))
* a picked username keeps its capitals in the filters ([#964](https://github.com/Danube-Labs/javv/issues/964)) ([5d5323a](https://github.com/Danube-Labs/javv/commit/5d5323a31d188b1317b7ba8e8eac468a702bfaee))
* a saved view refuses the filter pairs that findings refuses ([#974](https://github.com/Danube-Labs/javv/issues/974)) ([5875cd9](https://github.com/Danube-Labs/javv/commit/5875cd99241457793be9f6c045cc830ca02f3e11)), closes [#969](https://github.com/Danube-Labs/javv/issues/969)
* a scheduled export refuses the filter pairs that findings refuses ([#970](https://github.com/Danube-Labs/javv/issues/970)) ([fa055cc](https://github.com/Danube-Labs/javv/commit/fa055cc2f4cbb1b6d1b3de73642ceec377385ce0)), closes [#962](https://github.com/Danube-Labs/javv/issues/962)
* the helm test pod of javv-opensearch meets pod security restricted ([#947](https://github.com/Danube-Labs/javv/issues/947)) ([174518c](https://github.com/Danube-Labs/javv/commit/174518cfd9eb76f4ebf4471dd05b8595afba0d78))
* the invite form says that a username is in lower case ([#967](https://github.com/Danube-Labs/javv/issues/967)) ([40229b3](https://github.com/Danube-Labs/javv/commit/40229b3792121c806ce2289fafe37db2288b9dd4))
* the scheduled export takes four more filters and names a blocked filter as the screen does ([#971](https://github.com/Danube-Labs/javv/issues/971)) ([06adad5](https://github.com/Danube-Labs/javv/commit/06adad536e44053c4fe90ef56a9c511255570ada)), closes [#962](https://github.com/Danube-Labs/javv/issues/962)

## [0.8.6](https://github.com/Danube-Labs/javv/compare/v0.8.5...v0.8.6) (2026-10-20)


### Bug Fixes

* the audit log names every action and shows the values of each settings change ([#934](https://github.com/Danube-Labs/javv/issues/934)) ([e5d848f](https://github.com/Danube-Labs/javv/commit/e5d848fd28e75647e460fe547556d229556b3e88))

## [0.8.5](https://github.com/Danube-Labs/javv/compare/v0.8.4...v0.8.5) (2026-10-19)


### Bug Fixes

* audit changes show plain field names and the reason of each change to not affected ([#932](https://github.com/Danube-Labs/javv/issues/932)) ([c9d3fb7](https://github.com/Danube-Labs/javv/commit/c9d3fb71f26bb43a1c09930ea266000739599ae1))
* each release keeps its own docs on the docs site ([#927](https://github.com/Danube-Labs/javv/issues/927)) ([463c066](https://github.com/Danube-Labs/javv/commit/463c0668b01be95087e3a7b6b88999eabe2d59ea))
* the activity card shows a new reason as its plain label ([#930](https://github.com/Danube-Labs/javv/issues/930)) ([5e507b5](https://github.com/Danube-Labs/javv/commit/5e507b58ef732a6824cb95154d9e29c2f8cb7593))
* the frontend server closes an idle backend connection before the backend does ([#929](https://github.com/Danube-Labs/javv/issues/929)) ([89f8bf7](https://github.com/Danube-Labs/javv/commit/89f8bf72237244b4e730ee65601b8c7d85f4d39f))

## [0.8.4](https://github.com/Danube-Labs/javv/compare/v0.8.3...v0.8.4) (2026-10-19)


### Features

* a loading bar in the top bar, and page code that loads early ([#904](https://github.com/Danube-Labs/javv/issues/904)) ([a944b39](https://github.com/Danube-Labs/javv/commit/a944b3946c11e8e31bef02e304cf82c474285223))
* pages and their data come in with a short fade, and the header card stretches ([#905](https://github.com/Danube-Labs/javv/issues/905)) ([72e6bbe](https://github.com/Danube-Labs/javv/commit/72e6bbebb12e7b41a886edff24a955aaa39da3c4))


### Bug Fixes

* a finding's activity card shows a bulk change with its state and note ([#917](https://github.com/Danube-Labs/javv/issues/917)) ([d7541fb](https://github.com/Danube-Labs/javv/commit/d7541fba8fa2752c1b889a430df98b5b5a1a0333))
* **deps:** update dependency fastapi to &gt;=0.146,&lt;0.147 ([#923](https://github.com/Danube-Labs/javv/issues/923)) ([3542ea6](https://github.com/Danube-Labs/javv/commit/3542ea643d5358c807d2cf5cdd31fb429b9713a5))
* plain reason text, the finding page after a decision, and the revoke toast ([#915](https://github.com/Danube-Labs/javv/issues/915)) ([7a872bc](https://github.com/Danube-Labs/javv/commit/7a872bcc0efa6697ee3bbb0aac8ab38222e479b7))
* the activity card names each action with the audit log's action pill ([#920](https://github.com/Danube-Labs/javv/issues/920)) ([bb81d91](https://github.com/Danube-Labs/javv/commit/bb81d915aadb2bf49cb470dbf4854e19c4db0e22))
* the audit read for one finding also returns the bulk changes that included it ([#916](https://github.com/Danube-Labs/javv/issues/916)) ([766d92c](https://github.com/Danube-Labs/javv/commit/766d92c77a296526ee00581abf42ea56091aeae0))

## [0.8.3](https://github.com/Danube-Labs/javv/compare/v0.8.2...v0.8.3) (2026-10-17)


### Features

* owner-kind buttons on the scan scope page, with a typed list for other kinds ([#900](https://github.com/Danube-Labs/javv/issues/900)) ([cffb5d3](https://github.com/Danube-Labs/javv/commit/cffb5d335cb5960f2d54f1a21ddf59e0f44af237))
* the scanner logs what the scan scope skipped in each cycle ([#901](https://github.com/Danube-Labs/javv/issues/901)) ([6f9039e](https://github.com/Danube-Labs/javv/commit/6f9039e7e27c7438b770489a8ee0957671a0a8a3))


### Bug Fixes

* **deps:** update dependency zensical to v0.0.71 ([#893](https://github.com/Danube-Labs/javv/issues/893)) ([27f8763](https://github.com/Danube-Labs/javv/commit/27f8763ebcc74bc76e06ed6e43ce33185bb7c63b))
* role boundaries and credential copies from the 0.8.2 security review (backend) ([#897](https://github.com/Danube-Labs/javv/issues/897)) ([8df0bf9](https://github.com/Danube-Labs/javv/commit/8df0bf97446fd568f28f9144977f843d02deeb95))
* security headers and role-aware triage controls from the 0.8.2 security review (web app) ([#898](https://github.com/Danube-Labs/javv/issues/898)) ([2cc12f4](https://github.com/Danube-Labs/javv/commit/2cc12f46c925d589008d1405ef3ff5f2b1c94499))

## [0.8.2](https://github.com/Danube-Labs/javv/compare/v0.8.1...v0.8.2) (2026-10-16)


### Features

* deploy/compose/setup.sh makes .env with random secrets and shows the admin password once ([#870](https://github.com/Danube-Labs/javv/issues/870)) ([856b5ec](https://github.com/Danube-Labs/javv/commit/856b5ec18d96d8d40cef3722bab244a783f3f26f)), closes [#869](https://github.com/Danube-Labs/javv/issues/869)
* the scanners pull images from private registries with a login that the chart mounts ([#880](https://github.com/Danube-Labs/javv/issues/880)) ([d02b951](https://github.com/Danube-Labs/javv/commit/d02b951f4886c0241cf0319f1e6259bbbebcd5e6))


### Bug Fixes

* a sign-in whose cookie the browser did not keep says why, not success ([#871](https://github.com/Danube-Labs/javv/issues/871)) ([669ad0c](https://github.com/Danube-Labs/javv/commit/669ad0c49843baae59bb26d48fd5828998526c4c)), closes [#869](https://github.com/Danube-Labs/javv/issues/869)
* bootstrap reads the mapping of an index behind an alias of the same name ([#876](https://github.com/Danube-Labs/javv/issues/876)) ([e874587](https://github.com/Danube-Labs/javv/commit/e87458747aa6d32441afff61bd2e5791a7419688))
* findings and running images open with a bad stored hidden-columns value ([#882](https://github.com/Danube-Labs/javv/issues/882)) ([13a09b4](https://github.com/Danube-Labs/javv/commit/13a09b4de3ac16950dc6b3e0df4a8a5b87fbeb78))

## [0.8.1](https://github.com/Danube-Labs/javv/compare/v0.8.0...v0.8.1) (2026-10-15)


### Features

* the guide's section heads are bands in the table-head colors ([#864](https://github.com/Danube-Labs/javv/issues/864)) ([0583a3a](https://github.com/Danube-Labs/javv/commit/0583a3a53c7fbad1e77e955f3ca4d536a5bbfff2))


### Bug Fixes

* a scheduled bulk triage checks its patch, at enqueue and in the drain ([#855](https://github.com/Danube-Labs/javv/issues/855)) ([59a9ec4](https://github.com/Danube-Labs/javv/commit/59a9ec4f6b216658c409421c333845fabd0de7c1))

## [0.8.0](https://github.com/Danube-Labs/javv/compare/v0.7.2...v0.8.0) (2026-10-14)


### Bug Fixes

* a 422 from a field check names the field and the reason, not the value sent ([#849](https://github.com/Danube-Labs/javv/issues/849)) ([1bf192f](https://github.com/Danube-Labs/javv/commit/1bf192f860d884949ff65ce69b2907e9e85358ae))
* a full or red store says so, an overloaded one says busy, and readiness stays up ([#843](https://github.com/Danube-Labs/javv/issues/843)) ([5858383](https://github.com/Danube-Labs/javv/commit/5858383653037fc988bbf4311d3bc6349404bd30))
* cluster delete holds for re-deletes, mints, the bring back race and the nightly pass ([#834](https://github.com/Danube-Labs/javv/issues/834)) ([9a60db0](https://github.com/Danube-Labs/javv/commit/9a60db0b895ec7bd07fc49158d24048cdf1c5a10))
* **deps:** update dependency zensical to v0.0.70 ([#838](https://github.com/Danube-Labs/javv/issues/838)) ([6399aca](https://github.com/Danube-Labs/javv/commit/6399aca4b2fad10258a5d4deb4a0656ceb286710))
* index-map has the new ingest reasons, comments explain, mints log the tombstone they end ([#836](https://github.com/Danube-Labs/javv/issues/836)) ([39e4014](https://github.com/Danube-Labs/javv/commit/39e401456ea6d7f26074914db4d8dbf0dcf0b310))
* ingest refuses made-up scan orders, wrong clocks and naive times; a lost store is a 503 ([#835](https://github.com/Danube-Labs/javv/issues/835)) ([c290f37](https://github.com/Danube-Labs/javv/commit/c290f375c4900a2aeff3cd39365be929e4c23a8e))
* password changes journal first, and sign-in says when a session or a change ended ([#841](https://github.com/Danube-Labs/javv/issues/841)) ([3977cdd](https://github.com/Danube-Labs/javv/commit/3977cddd25eea5ebbcc563783c4615249d7b5851))
* refused reads say so instead of showing an empty or stale answer ([#840](https://github.com/Danube-Labs/javv/issues/840)) ([281abed](https://github.com/Danube-Labs/javv/commit/281abed05d1d2c4917a07f8d47f22d88a571fcf7))
* release workflows: syft and the self-scan grype by digest, and a re-run signs what is published ([#847](https://github.com/Danube-Labs/javv/issues/847)) ([b95b16d](https://github.com/Danube-Labs/javv/commit/b95b16d33b11d4df9b83fb2f8a5d136584d37d3c))
* retirement notices: a shared code for the mid-delete 409, one bulk write, names in the bell, ticking fleet chips ([#846](https://github.com/Danube-Labs/javv/issues/846)) ([3ba9a0e](https://github.com/Danube-Labs/javv/commit/3ba9a0e972df5ca2c694694bab36679b1b40c640))
* serve the fonts from the app, with spline sans mono as the mono face ([#827](https://github.com/Danube-Labs/javv/issues/827)) ([8130999](https://github.com/Danube-Labs/javv/commit/813099938cd25eb3a37a161d8b30e4e664a0c320))
* the scanner pulls the digest a pod runs, and a cycle retries for up to 6 minutes ([#837](https://github.com/Danube-Labs/javv/issues/837)) ([0eeda33](https://github.com/Danube-Labs/javv/commit/0eeda33f8bccfaed05d7d24151e973a8c1df6f82))
* the web app closes the searches it leaves, and Prev from the last page works ([#845](https://github.com/Danube-Labs/javv/issues/845)) ([581fa8f](https://github.com/Danube-Labs/javv/commit/581fa8ffa276cb976a4187eccee4500abd323d5e))


### Miscellaneous Chores

* the next release is 0.8.0, and its upgrade note says so ([#853](https://github.com/Danube-Labs/javv/issues/853)) ([11ceb2d](https://github.com/Danube-Labs/javv/commit/11ceb2d9cb2f6559b909549bd50ed6f266c85999))

## [0.7.2](https://github.com/Danube-Labs/javv/compare/v0.7.1...v0.7.2) (2026-10-11)


### Bug Fixes

* a fresh install can mint its first token and read its settings pages ([#820](https://github.com/Danube-Labs/javv/issues/820)) ([436e91e](https://github.com/Danube-Labs/javv/commit/436e91e265124da8a0f9e5eda35a55dcbb4750f0))
* a refused read no longer reads as an empty answer ([#821](https://github.com/Danube-Labs/javv/issues/821)) ([601385e](https://github.com/Danube-Labs/javv/commit/601385ef07521a0309f6326a49582d37f39ff356))
* scan pods started by digest through the pullable image_id reference ([#819](https://github.com/Danube-Labs/javv/issues/819)) ([2b0e9c2](https://github.com/Danube-Labs/javv/commit/2b0e9c2ee25f7171784bee309cb084987346381a))
* the primary button presses in with a ring ([#824](https://github.com/Danube-Labs/javv/issues/824)) ([373254e](https://github.com/Danube-Labs/javv/commit/373254e37217594c9171932d88aa4e175c826761))

## [0.7.1](https://github.com/Danube-Labs/javv/compare/v0.7.0...v0.7.1) (2026-10-10)


### Bug Fixes

* a cluster or window change waits for the navigation under way ([#810](https://github.com/Danube-Labs/javv/issues/810)) ([9727c39](https://github.com/Danube-Labs/javv/commit/9727c395a365cefb7c52a863c74a2851074befcb))
* a session with a temporary password reaches only the password change, reads included ([#805](https://github.com/Danube-Labs/javv/issues/805)) ([beb6ef2](https://github.com/Danube-Labs/javv/commit/beb6ef2a692de7947b6eac9ca59a12a83eb00572))
* every read checks that an ok reply's body arrived, and a lost token value says so ([#813](https://github.com/Danube-Labs/javv/issues/813)) ([5eec52e](https://github.com/Danube-Labs/javv/commit/5eec52e7bd01095048ec944d76c074860b1995c8))
* overview reads survive an ok reply with no body, and logged errors say where they threw ([#812](https://github.com/Danube-Labs/javv/issues/812)) ([4f36248](https://github.com/Danube-Labs/javv/commit/4f3624854075b53aef5ef82b6622ec5510415fca))
* the rig login helpers read with the session the password change returns ([#808](https://github.com/Danube-Labs/javv/issues/808)) ([a58e788](https://github.com/Danube-Labs/javv/commit/a58e78810817b3a97e1ae7252293270b0b06e8e6))

## [0.7.0](https://github.com/Danube-Labs/javv/compare/v0.6.3...v0.7.0) (2026-10-09)


### Features

* rename JAVV_TOKEN_PEPPER to JAVV_SECRET_KEY, and fix the docs site ([#795](https://github.com/Danube-Labs/javv/issues/795)) ([2a78774](https://github.com/Danube-Labs/javv/commit/2a78774d13537d887614c74d2977723f6fd0b420))


### Miscellaneous Chores

* each release publishes its docs version and latest, and m10 closes with 0.7.0 ([#798](https://github.com/Danube-Labs/javv/issues/798)) ([2d7e158](https://github.com/Danube-Labs/javv/commit/2d7e15839a8b6b3a771fca837dc4afcf56b09bbb))

## [0.6.3](https://github.com/Danube-Labs/javv/compare/v0.6.2...v0.6.3) (2026-10-09)


### Bug Fixes

* **deps:** update dependency fastapi to &gt;=0.143,&lt;0.144 ([#783](https://github.com/Danube-Labs/javv/issues/783)) ([5a23216](https://github.com/Danube-Labs/javv/commit/5a23216f15cee6549f9bdadb9df8c62618ef6a4e))

## [0.6.2](https://github.com/Danube-Labs/javv/compare/v0.6.1...v0.6.2) (2026-10-08)


### Features

* a countdown, a fleet chip and a bell notice before a silent cluster is retired ([#777](https://github.com/Danube-Labs/javv/issues/777)) ([f6b2fcb](https://github.com/Danube-Labs/javv/commit/f6b2fcbb66b87774aa9b01126890f3f6f4b0a81a))
* a reset command for a forgotten password when no admin can sign in ([#762](https://github.com/Danube-Labs/javv/issues/762)) ([21ae542](https://github.com/Danube-Labs/javv/commit/21ae5425a4cf8b440dfd47e17a17235ba0de9d6d))
* delete a retired cluster, everything but its audit rows, matched by its exact id ([#775](https://github.com/Danube-Labs/javv/issues/775)) ([b483e27](https://github.com/Danube-Labs/javv/commit/b483e2732f899b18b7ee81aed081bfc8e561676f))
* refuse bring back mid-delete, say a manual retire needs a new token, and recheck deletes ([#779](https://github.com/Danube-Labs/javv/issues/779)) ([f868a07](https://github.com/Danube-Labs/javv/commit/f868a07e91ee9ee1cefeb40dcd321d398b139b65))
* retire silent clusters automatically or by hand, off the cluster list with their data kept ([#768](https://github.com/Danube-Labs/javv/issues/768)) ([6579ff0](https://github.com/Danube-Labs/javv/commit/6579ff0e7b53dcca87972ed9a40a83ae9a551e5b))
* retire, bring back and delete clusters, and the retirement window, in settings cluster ([#776](https://github.com/Danube-Labs/javv/issues/776)) ([ae186a8](https://github.com/Danube-Labs/javv/commit/ae186a835b3c12a29a7a62ca6d29282b2c5f8be1))
* the sign-in screen says what to do about a forgotten password ([#763](https://github.com/Danube-Labs/javv/issues/763)) ([2aed81e](https://github.com/Danube-Labs/javv/commit/2aed81e4c240353b119ec3a49fac3df19edfe044))


### Bug Fixes

* drop minio from the dev seed, since docker hub no longer serves its pinned tag ([#767](https://github.com/Danube-Labs/javv/issues/767)) ([49a5c55](https://github.com/Danube-Labs/javv/commit/49a5c55bc57486a55c2fbf4ab50b3e3155640311))

## [0.6.1](https://github.com/Danube-Labs/javv/compare/v0.6.0...v0.6.1) (2026-10-06)


### Bug Fixes

* the release smoke sets every compose secret, and the release pr gets its chart readmes ([#753](https://github.com/Danube-Labs/javv/issues/753)) ([1299ad8](https://github.com/Danube-Labs/javv/commit/1299ad81e2d022534b4625ede5bd7c06ff5b9853))

## [0.6.0](https://github.com/Danube-Labs/javv/compare/v0.5.1...v0.6.0) (2026-10-06)


### Features

* a release publishes the three charts to ghcr, signed ([#743](https://github.com/Danube-Labs/javv/issues/743)) ([e04ab83](https://github.com/Danube-Labs/javv/commit/e04ab83c83074df95c4dbd096682754833ccd088))
* compose runs opensearch with its login on ([#733](https://github.com/Danube-Labs/javv/issues/733)) ([6c5ed35](https://github.com/Danube-Labs/javv/commit/6c5ed3595573a25bcb5b5577d39189d2c49195f4))
* the backend signs in to a secured opensearch, through one client factory ([#731](https://github.com/Danube-Labs/javv/issues/731)) ([de2a875](https://github.com/Danube-Labs/javv/commit/de2a87551299c557fec104b761ba26b1a1163e49))
* the backend signs in to opensearch as javv, a least-privilege role ([#745](https://github.com/Danube-Labs/javv/issues/745)) ([9613caf](https://github.com/Danube-Labs/javv/commit/9613caf2eaa8943eb7911eafa8f5f424f264622a))
* the charts create the javv user and role, and the app signs in as it ([#748](https://github.com/Danube-Labs/javv/issues/748)) ([498e7a8](https://github.com/Danube-Labs/javv/commit/498e7a8f99fc6ee3ad82d955656d5f25130a0176))
* the javv chart, the backend and frontend from the compose file ([#740](https://github.com/Danube-Labs/javv/issues/740)) ([db1d615](https://github.com/Danube-Labs/javv/commit/db1d6158390f3dbc81f6cabebc2be31d3b02e166))
* the javv-opensearch chart, opensearch with its login on and admin alone ([#738](https://github.com/Danube-Labs/javv/issues/738)) ([1b51647](https://github.com/Danube-Labs/javv/commit/1b516470f2361802b62d3f12534a82f066c07e23))
* the javv-scanner chart, a cronjob and a vuln-db cache per scanner ([#741](https://github.com/Danube-Labs/javv/issues/741)) ([63bc658](https://github.com/Danube-Labs/javv/commit/63bc658bca7758d6211d3a02ec141c995f67daa3))
* the release signs the app images, with an sbom attestation ([#742](https://github.com/Danube-Labs/javv/issues/742)) ([6568349](https://github.com/Danube-Labs/javv/commit/65683499ecd197ee063ea20c7120b4dca431d39c))


### Bug Fixes

* compose's opensearch starts with admin as its only user ([#737](https://github.com/Danube-Labs/javv/issues/737)) ([f545e9d](https://github.com/Danube-Labs/javv/commit/f545e9d074de6668156b92df906893b3a521f729))
* the charts ci step fails on a failed render or a missing image ([#744](https://github.com/Danube-Labs/javv/issues/744)) ([6f4e336](https://github.com/Danube-Labs/javv/commit/6f4e33600e8f29b70bd8ec15f43605b20d7440ed))
* the password change says the 12-character rule and why a password was refused ([#727](https://github.com/Danube-Labs/javv/issues/727)) ([4a86e81](https://github.com/Danube-Labs/javv/commit/4a86e8107351038c0797d95cc5eaf7d9b5c4dafb))


### Miscellaneous Chores

* cut the 0.6.0 minor release ([#751](https://github.com/Danube-Labs/javv/issues/751)) ([5c572ad](https://github.com/Danube-Labs/javv/commit/5c572ad3009fb05ff7d8beb02fc6f648b22d3871))

## [0.5.1](https://github.com/Danube-Labs/javv/compare/v0.5.0...v0.5.1) (2026-10-04)


### Features

* a release publishes the app images, and the compose file runs them ([#723](https://github.com/Danube-Labs/javv/issues/723)) ([dad731f](https://github.com/Danube-Labs/javv/commit/dad731f63e6ecab05dc531f63920ae1d8dc0d6b7))
* docker compose runs the whole stack on one machine, with a deploy guide ([#720](https://github.com/Danube-Labs/javv/issues/720)) ([e831ce0](https://github.com/Danube-Labs/javv/commit/e831ce019832cb480a995d513831652554b5635f))
* the backend image, and a setting for the session cookie's Secure flag ([#716](https://github.com/Danube-Labs/javv/issues/716)) ([bbd55cf](https://github.com/Danube-Labs/javv/commit/bbd55cf81095ef028229582b6e670da61fa88ada))
* the frontend image, with a server that serves the app and forwards to the backend ([#718](https://github.com/Danube-Labs/javv/issues/718)) ([31a34df](https://github.com/Danube-Labs/javv/commit/31a34dfd1b356928ac131c09a82b49235ff19704))

## [0.5.0](https://github.com/Danube-Labs/javv/compare/v0.4.13...v0.5.0) (2026-10-03)


### Features

* a crash page inside the frame, and a static maintenance page ([#688](https://github.com/Danube-Labs/javv/issues/688)) ([8f89011](https://github.com/Danube-Labs/javv/commit/8f89011a79979f57f4b6e64ea5938afd9679a410))
* one registry and one lease for every background job, the schedule maths and the scheduler settings ([#692](https://github.com/Danube-Labs/javv/issues/692)) ([87a704f](https://github.com/Danube-Labs/javv/commit/87a704f0cd0c16f019f824a9fc64b17ad99ca98f))
* the audit log opens without sign-ins, and a triage change can be undone ([#686](https://github.com/Danube-Labs/javv/issues/686)) ([e03213a](https://github.com/Danube-Labs/javv/commit/e03213ae968ed3591668a1cf45ce369194573c2c))
* the backend runs its own background jobs on cron schedules ([#693](https://github.com/Danube-Labs/javv/issues/693)) ([f637fed](https://github.com/Danube-Labs/javv/commit/f637fed0c67946f81bd9d2391b9b8b2fb731bdd8))
* the Guide explains a state against a risk acceptance, and the Approval list ([#700](https://github.com/Danube-Labs/javv/issues/700)) ([f0b15ba](https://github.com/Danube-Labs/javv/commit/f0b15baa21bc96f948d66e091d45a65a99ed35bf)), closes [#698](https://github.com/Danube-Labs/javv/issues/698)
* the job cards on the Data inspector become one table with column headers ([#696](https://github.com/Danube-Labs/javv/issues/696)) ([2a9eb30](https://github.com/Danube-Labs/javv/commit/2a9eb303d500896ff26aade7508871c5818c6e56))
* the jobs route lists every background job with its schedule and health ([#694](https://github.com/Danube-Labs/javv/issues/694)) ([9721e64](https://github.com/Danube-Labs/javv/commit/9721e64082f2a0610e281a21d1e2df90e5e34f69))
* the Scheduled jobs card on the Data inspector, with a status chip per job ([#695](https://github.com/Danube-Labs/javv/issues/695)) ([71c3df8](https://github.com/Danube-Labs/javv/commit/71c3df8af331b677c475c307c31d7f533a6f3e9d))


### Bug Fixes

* a dead backend is reported as the server, not as a wrong password or OpenSearch ([#689](https://github.com/Danube-Labs/javv/issues/689)) ([a4493bb](https://github.com/Danube-Labs/javv/commit/a4493bb925a24d100e3100c15d8cb9f3b0a232f4))
* an image that cannot be scanned no longer freezes the running-images view ([#690](https://github.com/Danube-Labs/javv/issues/690)) ([ccc52ab](https://github.com/Danube-Labs/javv/commit/ccc52abc2c1921955f2076f540a7e7e2dbc2ea24))
* expiry stored in UTC, lifecycle errors fail the run, jobs list needs the inspect permission ([#709](https://github.com/Danube-Labs/javv/issues/709)) ([567e73e](https://github.com/Danube-Labs/javv/commit/567e73e189772bef2d0f67a838f8d5dfa3469d70))
* small findings from the design review (wording, headings, scope legend, empty pager) ([#685](https://github.com/Danube-Labs/javv/issues/685)) ([2fa5d7c](https://github.com/Danube-Labs/javv/commit/2fa5d7c3e619cf371f5e554c34be38a096197879))
* stale survives decision re-projection, and token rotation no longer mass-stales ([#708](https://github.com/Danube-Labs/javv/issues/708)) ([87fec5f](https://github.com/Danube-Labs/javv/commit/87fec5f9c61a98d886b86fc137a7cf707571b737))


### Miscellaneous Chores

* cut the 0.5.0 minor release ([#713](https://github.com/Danube-Labs/javv/issues/713)) ([01b8018](https://github.com/Danube-Labs/javv/commit/01b8018cc568ea6695fbf9c3eae048b772dae7b4))

## [0.4.13](https://github.com/Danube-Labs/javv/compare/v0.4.12...v0.4.13) (2026-10-02)


### Bug Fixes

* three layout glitches (settings tabs and image detail at 1024, empty trend chart) ([#682](https://github.com/Danube-Labs/javv/issues/682)) ([0b86ea5](https://github.com/Danube-Labs/javv/commit/0b86ea51b54838b9e88b5eada07ae8090894a742))

## [0.4.12](https://github.com/Danube-Labs/javv/compare/v0.4.11...v0.4.12) (2026-10-02)


### Bug Fixes

* filters and labels say things by their display names, not the stored values ([#678](https://github.com/Danube-Labs/javv/issues/678)) ([a3acb86](https://github.com/Danube-Labs/javv/commit/a3acb86ec92e31a3510d71d501a220b49749f7da))
* open any table row from the keyboard, through a real link on its identifier ([#677](https://github.com/Danube-Labs/javv/issues/677)) ([f9fe4c1](https://github.com/Danube-Labs/javv/commit/f9fe4c1bfe6938cd7a05b4147c84caa4a593e513)), closes [#674](https://github.com/Danube-Labs/javv/issues/674)

## [0.4.11](https://github.com/Danube-Labs/javv/compare/v0.4.10...v0.4.11) (2026-10-02)


### Bug Fixes

* a page for unknown addresses, named settings inputs, and a bulk triage dialog that helps ([#676](https://github.com/Danube-Labs/javv/issues/676)) ([38c8a87](https://github.com/Danube-Labs/javv/commit/38c8a8754860b9e9efa3d85de7debaec77131b7d)), closes [#674](https://github.com/Danube-Labs/javv/issues/674)
* give status its own colours, one caution amber, and ramps that read in grayscale ([#673](https://github.com/Danube-Labs/javv/issues/673)) ([f9b9bfe](https://github.com/Danube-Labs/javv/commit/f9b9bfef0302a956b081da771a22d0022c675fc8)), closes [#659](https://github.com/Danube-Labs/javv/issues/659)
* open the clicked cluster or saved view on the first click, and gate it in the smoke ([#668](https://github.com/Danube-Labs/javv/issues/668)) ([60ff430](https://github.com/Danube-Labs/javv/commit/60ff43093d2b52b4efdd7a6fd40e123de74aac40)), closes [#666](https://github.com/Danube-Labs/javv/issues/666)

## [0.4.10](https://github.com/Danube-Labs/javv/compare/v0.4.9...v0.4.10) (2026-10-01)


### Bug Fixes

* drop internal decision codes from ui copy and say why instead ([#665](https://github.com/Danube-Labs/javv/issues/665)) ([c97d998](https://github.com/Danube-Labs/javv/commit/c97d998ea2cd7522643af40a4ef98dd9e8b07693))
* no em dashes in copy, one muted hyphen for empty values, and a test that keeps it so ([#661](https://github.com/Danube-Labs/javv/issues/661)) ([0b283f5](https://github.com/Danube-Labs/javv/commit/0b283f59c6c8a8e012b7da327313c525c9c95281)), closes [#652](https://github.com/Danube-Labs/javv/issues/652)

## [0.4.9](https://github.com/Danube-Labs/javv/compare/v0.4.8...v0.4.9) (2026-10-01)


### Bug Fixes

* fit every screen at 1024, 1366 and 1920, and check it in the visual rig ([#658](https://github.com/Danube-Labs/javv/issues/658)) ([af5d9ff](https://github.com/Danube-Labs/javv/commit/af5d9ff64bfeec7c72ca5bb2f2104d3c396a4b2a))
* say when the scanner freshness check fails instead of staying silent ([#656](https://github.com/Danube-Labs/javv/issues/656)) ([4940288](https://github.com/Danube-Labs/javv/commit/49402888f881cc2c734697e9f758c1c0e43f031a))

## [0.4.8](https://github.com/Danube-Labs/javv/compare/v0.4.7...v0.4.8) (2026-10-01)


### Features

* add a push mode to the scanner compatibility gate ([#636](https://github.com/Danube-Labs/javv/issues/636)) ([e57ee58](https://github.com/Danube-Labs/javv/commit/e57ee5801687b0be197e7c6dca5cb115e5fca77f)), closes [#631](https://github.com/Danube-Labs/javv/issues/631)
* add the about page with the running stack, diagnostics and docs links ([#648](https://github.com/Danube-Labs/javv/issues/648)) ([d2957f9](https://github.com/Danube-Labs/javv/commit/d2957f96a971d3a55f289c89202c1f36cb7436c1))
* add the guide page, how to read javv, and split it from about ([#653](https://github.com/Danube-Labs/javv/issues/653)) ([83180f6](https://github.com/Danube-Labs/javv/commit/83180f6b8f2e54219b092f19d85f48a216a70ac3))
* check every scanner version's real push against the store in ci ([#638](https://github.com/Danube-Labs/javv/issues/638)) ([77f3cfd](https://github.com/Danube-Labs/javv/commit/77f3cfd70a0c4e2ea46cfe8a3cd274e7f65f208c)), closes [#631](https://github.com/Danube-Labs/javv/issues/631)
* link the freshness banner and the ingest strip to the guide ([#654](https://github.com/Danube-Labs/javv/issues/654)) ([e4b8d61](https://github.com/Danube-Labs/javv/commit/e4b8d61d07ad7c3aa52ac6be1811d567573b4a0c))
* report the running version on /api/v1/meta and in the bootstrap log ([#629](https://github.com/Danube-Labs/javv/issues/629)) ([77d5581](https://github.com/Danube-Labs/javv/commit/77d558124e23d02bddfdbc919f33f12a723f5073)), closes [#261](https://github.com/Danube-Labs/javv/issues/261)
* show the running versions in the sidebar footer ([#635](https://github.com/Danube-Labs/javv/issues/635)) ([d626230](https://github.com/Danube-Labs/javv/commit/d62623027c60c44b937144a214a4962d28a7a220)), closes [#261](https://github.com/Danube-Labs/javv/issues/261)


### Bug Fixes

* carry the request's id on every error response and crash log line ([#645](https://github.com/Danube-Labs/javv/issues/645)) ([64a3d16](https://github.com/Danube-Labs/javv/commit/64a3d168b56268703168814d7ac53923cfa99d25))
* **deps:** update dependency fastapi to &gt;=0.141,&lt;0.142 ([#626](https://github.com/Danube-Labs/javv/issues/626)) ([89240c7](https://github.com/Danube-Labs/javv/commit/89240c795662ee6786e89fa89857a53859958370))
* drift-check the docs that state the supported scanner versions ([#642](https://github.com/Danube-Labs/javv/issues/642)) ([64f500f](https://github.com/Danube-Labs/javv/commit/64f500ff585af7e84ceea44986c01e909996a0a8))
* keep the release version out of the pinned openapi snapshot ([#655](https://github.com/Danube-Labs/javv/issues/655)) ([8a81048](https://github.com/Danube-Labs/javv/commit/8a810481c8408ca6c34bae71dddcf8e8dc02adf5))
* pin docker digests in dockerfiles only, not in .python-version ([#618](https://github.com/Danube-Labs/javv/issues/618)) ([69e3641](https://github.com/Danube-Labs/javv/commit/69e36417c66d01a89a5fd05942515ff4ca623479))
* read stored settings leniently so a rollback can read settings a newer release saved ([#643](https://github.com/Danube-Labs/javv/issues/643)) ([88b595f](https://github.com/Danube-Labs/javv/commit/88b595fb92d7ed4f86ebff0a94e82bd56f621b56))
* run the scanner images as a non-root user on a read-only-ready filesystem ([#634](https://github.com/Danube-Labs/javv/issues/634)) ([f21d81d](https://github.com/Danube-Labs/javv/commit/f21d81dfefe8f95f108442306ae0308588b53393)), closes [#632](https://github.com/Danube-Labs/javv/issues/632)

## [0.4.7](https://github.com/Danube-Labs/javv/compare/v0.4.6...v0.4.7) (2026-09-29)


### Features

* sign the published scanner images with cosign keyless and attest their sboms ([#611](https://github.com/Danube-Labs/javv/issues/611)) ([ab0e6d4](https://github.com/Danube-Labs/javv/commit/ab0e6d4c9e6e79f759056dfbe6d7521ef076f995)), closes [#74](https://github.com/Danube-Labs/javv/issues/74)

## [0.4.6](https://github.com/Danube-Labs/javv/compare/v0.4.5...v0.4.6) (2026-09-27)


### Features

* **backend:** client-events beacon endpoint with namespaced re-emit (issue 453) ([#517](https://github.com/Danube-Labs/javv/issues/517)) ([0e32e0a](https://github.com/Danube-Labs/javv/commit/0e32e0add053b5be8f9c95ff6ec6c3d5b5e8d4db)), closes [#453](https://github.com/Danube-Labs/javv/issues/453)
* **backend:** count refused pushes per day per scanner ([#578](https://github.com/Danube-Labs/javv/issues/578)) ([2361acc](https://github.com/Danube-Labs/javv/commit/2361acc5a386e559a4c72e779d9dace9283cbcce)), closes [#575](https://github.com/Danube-Labs/javv/issues/575)
* **backend:** read one scanner's failed ingests, newest first ([#573](https://github.com/Danube-Labs/javv/issues/573)) ([ca49e69](https://github.com/Danube-Labs/javv/commit/ca49e69ae72b6e6f5b1b112bf2818d86ae53d77e)), closes [#357](https://github.com/Danube-Labs/javv/issues/357)
* **backend:** record ingests rejected past the token check, with lifecycle retention ([#572](https://github.com/Danube-Labs/javv/issues/572)) ([2109af7](https://github.com/Danube-Labs/javv/commit/2109af7ae9410c34f6f01e4a92dc078ffb259d4a)), closes [#357](https://github.com/Danube-Labs/javv/issues/357)
* **backend:** sweep expired login sessions past a grace window ([#558](https://github.com/Danube-Labs/javv/issues/558)) ([4ee2ff2](https://github.com/Danube-Labs/javv/commit/4ee2ff2905646fb0dbeda047911185b2ce7070f1)), closes [#532](https://github.com/Danube-Labs/javv/issues/532)
* **frontend:** report dropped beacon events and clip oversized field values (issue 519) ([#521](https://github.com/Danube-Labs/javv/issues/521)) ([cf3f5a0](https://github.com/Danube-Labs/javv/commit/cf3f5a0de886f18cd67844385dcf3bdd00e525eb))
* **frontend:** ship warn/error to the client-events beacon from lib/logger (issue 453) ([#518](https://github.com/Danube-Labs/javv/issues/518)) ([bc44c4a](https://github.com/Danube-Labs/javv/commit/bc44c4ab3913a9ee195666868822b470250c9cce))
* **frontend:** show each scanner's failed ingests on scanner status ([#574](https://github.com/Danube-Labs/javv/issues/574)) ([53d9abd](https://github.com/Danube-Labs/javv/commit/53d9abd556f8a0d256ccfcf08d5fe596c319c715)), closes [#357](https://github.com/Danube-Labs/javv/issues/357)
* **frontend:** show refused pushes per day under scan ingest ([#579](https://github.com/Danube-Labs/javv/issues/579)) ([550e331](https://github.com/Danube-Labs/javv/commit/550e331f685f8bdda170d4e2f1f59f7211ee4f80)), closes [#575](https://github.com/Danube-Labs/javv/issues/575)
* **ui:** recent sign-ins lens link on the users panel (issue 460 §2) ([#514](https://github.com/Danube-Labs/javv/issues/514)) ([560b71f](https://github.com/Danube-Labs/javv/commit/560b71fff9e1b46bc706f565f19e672966af55ec)), closes [#460](https://github.com/Danube-Labs/javv/issues/460)


### Bug Fixes

* **backend:** clear the stale flag once a scan confirms the finding gone ([#580](https://github.com/Danube-Labs/javv/issues/580)) ([f2cc037](https://github.com/Danube-Labs/javv/commit/f2cc037a057849859d484edf2674e9c76fad5cd0)), closes [#576](https://github.com/Danube-Labs/javv/issues/576)
* **backend:** drop test index templates with their indices ([#581](https://github.com/Danube-Labs/javv/issues/581)) ([08782e2](https://github.com/Danube-Labs/javv/commit/08782e2528e36a97767c808524eec5103314234d)), closes [#550](https://github.com/Danube-Labs/javv/issues/550)
* **backend:** log a warning on capped and rejected paths that only bumped a metric ([#562](https://github.com/Danube-Labs/javv/issues/562)) ([3722df8](https://github.com/Danube-Labs/javv/commit/3722df83d41afaf5508dce12b783a029e51a74bc)), closes [#523](https://github.com/Danube-Labs/javv/issues/523)
* **backend:** show fleet-wide audit rows on the audit log page ([#561](https://github.com/Danube-Labs/javv/issues/561)) ([1dfae86](https://github.com/Danube-Labs/javv/commit/1dfae868f96aa0e698e665ee27f156f0e48d2d7f)), closes [#559](https://github.com/Danube-Labs/javv/issues/559)
* **backend:** wait out the reclaimed job in its test, and log an unrecordable job ending ([#570](https://github.com/Danube-Labs/javv/issues/570)) ([e7cc2fd](https://github.com/Danube-Labs/javv/commit/e7cc2fdde70ebb8b76136940564920735e3d7e65)), closes [#566](https://github.com/Danube-Labs/javv/issues/566)
* **e2e:** metrics assertions fired on bodies that carried the counter ([#528](https://github.com/Danube-Labs/javv/issues/528)) ([dff5243](https://github.com/Danube-Labs/javv/commit/dff5243db3e74174f5a3ca35c9f188cef51ff9d4))
* **frontend:** guard beacon event names at build time and mark clipped values ([#569](https://github.com/Danube-Labs/javv/issues/569)) ([75b61bc](https://github.com/Danube-Labs/javv/commit/75b61bcfc15a74dd649b61b061f96138ca2a9f5b)), closes [#525](https://github.com/Danube-Labs/javv/issues/525)
* render exception tracebacks in json logs and redact them ([#590](https://github.com/Danube-Labs/javv/issues/590)) ([e71c509](https://github.com/Danube-Labs/javv/commit/e71c509ba4f869ec4ef604c69a9f59bbf450d41f)), closes [#589](https://github.com/Danube-Labs/javv/issues/589)

## [0.4.5](https://github.com/Danube-Labs/javv/compare/v0.4.4...v0.4.5) (2026-07-30)


### Features

* approvals queue CSV export ([#359](https://github.com/Danube-Labs/javv/issues/359), absorbing [#373](https://github.com/Danube-Labs/javv/issues/373)) ([#507](https://github.com/Danube-Labs/javv/issues/507)) ([b39c410](https://github.com/Danube-Labs/javv/commit/b39c410232290dbabbd136998d9d9ecd30c8dea3))
* contributors leaderboard CSV export ([#359](https://github.com/Danube-Labs/javv/issues/359)) ([#506](https://github.com/Danube-Labs/javv/issues/506)) ([0d63037](https://github.com/Danube-Labs/javv/commit/0d630372a5606e2fc972df247693e24d2a640139))
* package_name filter and the cve/package exclude twins ([#492](https://github.com/Danube-Labs/javv/issues/492)) ([#501](https://github.com/Danube-Labs/javv/issues/501)) ([0d5933d](https://github.com/Danube-Labs/javv/commit/0d5933d4bafd1b74c6f321183ab2c2c48bfb3aea))
* **ui:** click to exclude a value from the rail and the grids ([#349](https://github.com/Danube-Labs/javv/issues/349) §2) ([#491](https://github.com/Danube-Labs/javv/issues/491)) ([19697a5](https://github.com/Danube-Labs/javv/commit/19697a5de3a8ea4e9c5309ba352ddb1c55bf7fef))


### Bug Fixes

* **backend:** close the two pit-leak windows outside the reclaim guards ([#512](https://github.com/Danube-Labs/javv/issues/512)) ([5cb14a1](https://github.com/Danube-Labs/javv/commit/5cb14a12bf7aa8be727f6b5dc9f5030f9365043f)), closes [#509](https://github.com/Danube-Labs/javv/issues/509)
* **backend:** drain the commit race from both sides, not just the retry count ([#513](https://github.com/Danube-Labs/javv/issues/513)) ([795493a](https://github.com/Danube-Labs/javv/commit/795493acfccaf51e2463907e76a3b8c0e80603b8)), closes [#510](https://github.com/Danube-Labs/javv/issues/510)
* **frontend:** one csv-export path with try/finally: no more strandable buttons (issue 509) ([#511](https://github.com/Danube-Labs/javv/issues/511)) ([25e794b](https://github.com/Danube-Labs/javv/commit/25e794bcaa969137b5687adb153f3fc9028a8055)), closes [#509](https://github.com/Danube-Labs/javv/issues/509)
* **frontend:** stop the dev server watching the gitignored coverage dir ([#504](https://github.com/Danube-Labs/javv/issues/504)) ([ea04931](https://github.com/Danube-Labs/javv/commit/ea04931c5af6a2bc0082e08030deead96e4c167a)), closes [#502](https://github.com/Danube-Labs/javv/issues/502)
* **ui:** epss and mix bar tracks move onto --meter-track ([#498](https://github.com/Danube-Labs/javv/issues/498)) ([c93ce7c](https://github.com/Danube-Labs/javv/commit/c93ce7c90a3eb8098a26aac97983994836883286))
* **ui:** facet rail collapses long groups behind a show-all expander ([#500](https://github.com/Danube-Labs/javv/issues/500)) ([ffd0544](https://github.com/Danube-Labs/javv/commit/ffd05448adb7f69e15995815447d9550d00e280c))
* **ui:** make the grid value bar reachable, legible and pixel-crisp ([#496](https://github.com/Danube-Labs/javv/issues/496)) ([9d559fb](https://github.com/Danube-Labs/javv/commit/9d559fbb78c4fd9b4bd4de96650fac35760f8b41))
* **ui:** the two impeccable findings: a real layout animation and a phantom ([#495](https://github.com/Danube-Labs/javv/issues/495)) ([ee05668](https://github.com/Danube-Labs/javv/commit/ee05668e6a81847d85978035522189831a969212))

## [0.4.4](https://github.com/Danube-Labs/javv/compare/v0.4.3...v0.4.4) (2026-07-27)


### Features

* filter findings nobody owns: the unassigned flag ([#349](https://github.com/Danube-Labs/javv/issues/349) §1) ([#488](https://github.com/Danube-Labs/javv/issues/488)) ([674cd33](https://github.com/Danube-Labs/javv/commit/674cd33e09655508049e8d13521bb85a30bd297a))
* filter negation swept to running images, the audit trail and approvals ([#487](https://github.com/Danube-Labs/javv/issues/487)) ([e89ee6e](https://github.com/Danube-Labs/javv/commit/e89ee6ed86fa2b771186cc027853ee6a801832bc))


### Bug Fixes

* **ui:** five read-legibility defects: width, severity mix, dead column, bare counts, false empty states ([#486](https://github.com/Danube-Labs/javv/issues/486)) ([e5aeaad](https://github.com/Danube-Labs/javv/commit/e5aeaadd3cda29efca192c4e40e2f4bea3d4b1ab))

## [0.4.3](https://github.com/Danube-Labs/javv/compare/v0.4.2...v0.4.3) (2026-07-26)


### Bug Fixes

* **scanner:** assert the cluster reached matches JAVV_CLUSTER_ID ([#472](https://github.com/Danube-Labs/javv/issues/472)) ([b51d7bb](https://github.com/Danube-Labs/javv/commit/b51d7bb33db79c4d846b4f1cc2b1df021b4e9eb5)), closes [#470](https://github.com/Danube-Labs/javv/issues/470)

## [0.4.2](https://github.com/Danube-Labs/javv/compare/v0.4.1...v0.4.2) (2026-07-19)


### Features

* **backend:** system-jobs lease guards both doors + lifecycle dry-run ([#464](https://github.com/Danube-Labs/javv/issues/464)) ([9494d6a](https://github.com/Danube-Labs/javv/commit/9494d6a3abc2d3b9f74500790ed5ca3e11ec12de))
* **ui:** dry run button on the lifecycle repair row ([#465](https://github.com/Danube-Labs/javv/issues/465)) ([1b99e82](https://github.com/Danube-Labs/javv/commit/1b99e82031ec05859841431b8244ac6c82fc4a06))


### Bug Fixes

* **ui:** audit table: detail shrinks to content, target owns the slack ([#462](https://github.com/Danube-Labs/javv/issues/462)) ([d733424](https://github.com/Danube-Labs/javv/commit/d7334246a2379fa7085106cf63eecb33b826d018))

## [0.4.1](https://github.com/Danube-Labs/javv/compare/v0.4.0...v0.4.1) (2026-07-18)


### Features

* **backend:** repair-actions job surface: 202 triggers + lease/status ([#406](https://github.com/Danube-Labs/javv/issues/406) follow-up) ([af2e7fb](https://github.com/Danube-Labs/javv/commit/af2e7fb7f785e0932f8b6a8a2dbf27660aa236bb))
* **backend:** repair-actions surface: trigger the sanctioned jobs over http (issue 406) ([142827d](https://github.com/Danube-Labs/javv/commit/142827dabd7de174d4ab18fd3789a04a8f972c96)), closes [#406](https://github.com/Danube-Labs/javv/issues/406)
* data inspector: read-only store console ([#406](https://github.com/Danube-Labs/javv/issues/406)) ([#455](https://github.com/Danube-Labs/javv/issues/455)) ([3e2a787](https://github.com/Danube-Labs/javv/commit/3e2a7873513991822638714bddf8cb0ef5785503))
* **ui:** repair actions card on /inspect ([#406](https://github.com/Danube-Labs/javv/issues/406) follow-up) ([#457](https://github.com/Danube-Labs/javv/issues/457)) ([3c71b44](https://github.com/Danube-Labs/javv/commit/3c71b44986af931ec58179065937120d32c1d747))
* **ui:** topbar user menu + m9 cap-logging parity ([#450](https://github.com/Danube-Labs/javv/issues/450)) ([#451](https://github.com/Danube-Labs/javv/issues/451)) ([94d2ae3](https://github.com/Danube-Labs/javv/commit/94d2ae3cbca6981752d4a205d9aed6991e1e2dc4))


### Bug Fixes

* fleet-scoped events (auth, jobs, inspect) appear in the audit screen ([#458](https://github.com/Danube-Labs/javv/issues/458)) ([e791625](https://github.com/Danube-Labs/javv/commit/e791625e91057725ec0e6bfe70f03134c5475a18))

## [0.4.0](https://github.com/Danube-Labs/javv/compare/v0.3.11...v0.4.0) (2026-07-17)


### Features

* **fe:** m9f slice 1: emptystate kit, zero-clusters cold start, testable nav gate ([#441](https://github.com/Danube-Labs/javv/issues/441)) ([ea00e61](https://github.com/Danube-Labs/javv/commit/ea00e61c3c30635ce6984912e7d10f2eaf6e12ce)), closes [#40](https://github.com/Danube-Labs/javv/issues/40)
* **fe:** m9f slice 2: ⌘K command palette (global search + jump-to-screen) ([#443](https://github.com/Danube-Labs/javv/issues/443)) ([2535009](https://github.com/Danube-Labs/javv/commit/2535009eaf249c8dd9ad215674933b57f7b778a5))
* m9f slice 3: notification bell (poll, floating glass drawer, dismiss) + flat primary button ([#444](https://github.com/Danube-Labs/javv/issues/444)) ([e60712c](https://github.com/Danube-Labs/javv/commit/e60712cc402499a79074cfbc15ee4afdba00cc73))
* m9f slice 4: saved views v2, is/is-not filter negation, url-rewrite ownership fix ([#445](https://github.com/Danube-Labs/javv/issues/445)) ([05287b9](https://github.com/Danube-Labs/javv/commit/05287b99255e9f12b9683561b216863739616fe1))


### Bug Fixes

* **fe:** e2e paging spec polls the first grid query: skeleton rows race the cluster fetch ([#448](https://github.com/Danube-Labs/javv/issues/448)) ([d9214f3](https://github.com/Danube-Labs/javv/commit/d9214f3a097b6c28f088cb30db0ebca73ee7d392))


### Miscellaneous Chores

* cut the 0.4.0 minor release (m9f bolt) ([#449](https://github.com/Danube-Labs/javv/issues/449)) ([f2f7cc7](https://github.com/Danube-Labs/javv/commit/f2f7cc7a86769225027b4abaa5a351f490186a7d))

## [0.3.11](https://github.com/Danube-Labs/javv/compare/v0.3.10...v0.3.11) (2026-07-17)


### Features

* **backend:** per-cluster findings-cleanup window: override doc + per-tenant sweep ([#437](https://github.com/Danube-Labs/javv/issues/437)) ([c82a57e](https://github.com/Danube-Labs/javv/commit/c82a57ee6495e111109252a8baf2a2e054f3a1fc)), closes [#431](https://github.com/Danube-Labs/javv/issues/431)
* **fe:** cluster rides the url: global ?cluster= deep links (issue 433) ([#438](https://github.com/Danube-Labs/javv/issues/438)) ([239b827](https://github.com/Danube-Labs/javv/commit/239b82769a1a5ca3e3747ab4989e1f183100b12b)), closes [#433](https://github.com/Danube-Labs/javv/issues/433)
* **ui:** cve detail refresh: wide layout, transposed evidence, kit cards ([#434](https://github.com/Danube-Labs/javv/issues/434)) ([#439](https://github.com/Danube-Labs/javv/issues/439)) ([ed584f9](https://github.com/Danube-Labs/javv/commit/ed584f97b80db8b410bb50a47a9d08a5ad0ad3a2))
* **ui:** overview drops the duplicate scan-activity card for top-components + riskiest-images ([#426](https://github.com/Danube-Labs/javv/issues/426)) ([f258a6d](https://github.com/Danube-Labs/javv/commit/f258a6df1441dcf27067e2ba59c926a317b8a237))
* **ui:** section identity accents, scanner identity dots, slate table-head band ([#428](https://github.com/Danube-Labs/javv/issues/428)) ([3aa68de](https://github.com/Danube-Labs/javv/commit/3aa68decf41f680ba9fe3d415fc0127d5d68756f))


### Bug Fixes

* **fe:** clear grid rows on cluster/T switch: stale-tenant rows lingered under slow networks ([#436](https://github.com/Danube-Labs/javv/issues/436)) ([a39863f](https://github.com/Danube-Labs/javv/commit/a39863ffd6115fbb84a58e582f049ce3d7db37c5)), closes [#431](https://github.com/Danube-Labs/javv/issues/431)

## [0.3.10](https://github.com/Danube-Labs/javv/compare/v0.3.9...v0.3.10) (2026-07-16)


### Features

* **api:** team totals block on the contributors read ([#360](https://github.com/Danube-Labs/javv/issues/360)) ([1096ef4](https://github.com/Danube-Labs/javv/commit/1096ef4aa01258cd50a35fdb7a443d8ff5dbd5da))
* **backend:** approvals rail filters + facets on the queue endpoint (4b) ([#371](https://github.com/Danube-Labs/javv/issues/371)) ([d82d81f](https://github.com/Danube-Labs/javv/commit/d82d81f92391a11fe120a5a0371d7659ff6decb2)), closes [#38](https://github.com/Danube-Labs/javv/issues/38)
* **backend:** sla_clock_at: the materialized d21 group clock (issue 363, pr 1/2) ([#365](https://github.com/Danube-Labs/javv/issues/365)) ([1d92235](https://github.com/Danube-Labs/javv/commit/1d92235374e3ccee1b37eee2e25073a0416033b8)), closes [#363](https://github.com/Danube-Labs/javv/issues/363)
* **jobs:** findings long-window cleanup sweep: m9e slice 5, bolt wrap ([#412](https://github.com/Danube-Labs/javv/issues/412)) ([fd47ed4](https://github.com/Danube-Labs/javv/commit/fd47ed48f0c5291fc6334d5d60041aed75dff06c)), closes [#39](https://github.com/Danube-Labs/javv/issues/39)
* **scanner:** namespace scope lists take fnmatch globs ([#409](https://github.com/Danube-Labs/javv/issues/409)) ([fc7eba4](https://github.com/Danube-Labs/javv/commit/fc7eba4f934dcbbbe125a46b8bc05ef9867afb5b)), closes [#39](https://github.com/Danube-Labs/javv/issues/39)
* **ui:** approvals filter rail (m9d slice 4b, frontend) ([#372](https://github.com/Danube-Labs/javv/issues/372)) ([a74b4bb](https://github.com/Danube-Labs/javv/commit/a74b4bb57ce6952c471c91006ef76e09d205476b)), closes [#38](https://github.com/Danube-Labs/javv/issues/38)
* **ui:** m9d slice 1: the audit log on the prototype table grammar ([#353](https://github.com/Danube-Labs/javv/issues/353)) ([20b511c](https://github.com/Danube-Labs/javv/commit/20b511ce088ddd0a34629f795d08e008270617c0))
* **ui:** m9d slice 2: scanner status on the shared data-screen grammar ([#356](https://github.com/Danube-Labs/javv/issues/356)) ([e8c0529](https://github.com/Danube-Labs/javv/commit/e8c0529570ebeb8ec3e47641ebc270804fe5bc3f))
* **ui:** m9d slice 3: contributors on the shared data-screen grammar ([#361](https://github.com/Danube-Labs/javv/issues/361)) ([6f72897](https://github.com/Danube-Labs/javv/commit/6f72897fc494157b7732536b365c2d8efb7cd608)), closes [#38](https://github.com/Danube-Labs/javv/issues/38)
* **ui:** m9d slice 4: approvals review queue on the shared grammar ([#370](https://github.com/Danube-Labs/javv/issues/370)) ([a1a66bb](https://github.com/Danube-Labs/javv/commit/a1a66bb31d3898215ae47fbbbe9cf367cc27eae1)), closes [#38](https://github.com/Danube-Labs/javv/issues/38)
* **ui:** m9e slice 1: settings shell + SLA policy panel ([#405](https://github.com/Danube-Labs/javv/issues/405)) ([b8b672e](https://github.com/Danube-Labs/javv/commit/b8b672e88d4e1fb983b18d15a04f386e4340b859))
* **ui:** m9e slice 2: tokens, users & roles, cluster panels ([#407](https://github.com/Danube-Labs/javv/issues/407)) ([252675b](https://github.com/Danube-Labs/javv/commit/252675b9b152263e64a7611b404d173d27edaab3))
* **ui:** m9e slice 3: scan-scope editor + scanning panel ([#408](https://github.com/Danube-Labs/javv/issues/408)) ([3046502](https://github.com/Danube-Labs/javv/commit/304650213d3e1b390a5f07f30452886e74454b1c))
* **ui:** m9e slice 4: data & opensearch panel + live freshness banner ([#411](https://github.com/Danube-Labs/javv/issues/411)) ([dcd96bf](https://github.com/Danube-Labs/javv/commit/dcd96bf554b2bdd4336595711b7bb5b567a182cb))
* **ui:** sla-breached attribute chip on the findings rail (issue 363, pr 2/2) ([#366](https://github.com/Danube-Labs/javv/issues/366)) ([d6fb096](https://github.com/Danube-Labs/javv/commit/d6fb0960753cba00e3627ef443b33eebe238cfc8)), closes [#363](https://github.com/Danube-Labs/javv/issues/363)


### Bug Fixes

* **backend:** historical export reconstructs the cluster once (audit f-09) ([#397](https://github.com/Danube-Labs/javv/issues/397)) ([fda2990](https://github.com/Danube-Labs/javv/commit/fda29904df7d49b57c4019df4396da7417c5c9e5))
* **backend:** historical reads page to exhaustion, never a 10k cap (audit f-05/f-06) ([#392](https://github.com/Danube-Labs/javv/issues/392)) ([8de360b](https://github.com/Danube-Labs/javv/commit/8de360b178d1de35f837058bef7cc7fdf467643b))
* **backend:** jobs read to exhaustion: no 10k caps in rebuild/staleness ([#391](https://github.com/Danube-Labs/javv/issues/391)) ([#396](https://github.com/Danube-Labs/javv/issues/396)) ([863a6ab](https://github.com/Danube-Labs/javv/commit/863a6abc63bfa47aff4ff3e7270b58ae269d8a95))
* **backend:** one id for a notification's _id and notification_id (audit f-03/f-13) ([#390](https://github.com/Danube-Labs/javv/issues/390)) ([25aa1e8](https://github.com/Danube-Labs/javv/commit/25aa1e89983354d75456d1335d8a864342f6bd60))
* **backend:** report status + download are owner-scoped (audit f-01/f-12) ([#388](https://github.com/Danube-Labs/javv/issues/388)) ([d4a4238](https://github.com/Danube-Labs/javv/commit/d4a4238b03550d1d774fd9aad91913b4a5b6ebd8))
* **ui:** export dialog carries the whole lens + past-t schedules (audit f-07/f-08/f-11) ([#393](https://github.com/Danube-Labs/javv/issues/393)) ([100737a](https://github.com/Danube-Labs/javv/commit/100737a2c860119faef403470274711a44cb33a6))
* **ui:** image csv export is an authenticated read, not admin-only (audit f-10) ([#395](https://github.com/Danube-Labs/javv/issues/395)) ([7a93781](https://github.com/Danube-Labs/javv/commit/7a93781572ad7f48e966c019813dad710d46705d))
* **ui:** lenses never flash the amber quiet claim before data lands ([#355](https://github.com/Danube-Labs/javv/issues/355)) ([532f077](https://github.com/Danube-Labs/javv/commit/532f077dc0fe21a9192e59f30b0ce8ce7e743128)), closes [#38](https://github.com/Danube-Labs/javv/issues/38)
* **ui:** neutralize formula heads in the image csv export (audit f-02) ([#389](https://github.com/Danube-Labs/javv/issues/389)) ([d0279f0](https://github.com/Danube-Labs/javv/commit/d0279f037f2656cd804e604d3daff081f47882de))
* **ui:** rewound time chip names the viewed T from t itself ([#364](https://github.com/Danube-Labs/javv/issues/364)) ([04dbc7d](https://github.com/Danube-Labs/javv/commit/04dbc7d4e40e1b84168e4490eed07bd251c6acf0))
* **ui:** sla countdowns measure from the rewound t, never from today ([#362](https://github.com/Danube-Labs/javv/issues/362)) ([a6acdc5](https://github.com/Danube-Labs/javv/commit/a6acdc5bb5b4a8ac8550b3844042d1350ac4a944))

## [0.3.9](https://github.com/Danube-Labs/javv/compare/v0.3.8...v0.3.9) (2026-07-11)


### Features

* **ui:** chip language A: derived hues, severity escalation, one depth treatment ([#350](https://github.com/Danube-Labs/javv/issues/350)) ([229a728](https://github.com/Danube-Labs/javv/commit/229a728728fdb733ce81cac128da9ad1f91b444b))
* **ui:** grid ergonomics: column drag-reorder on findings + images, cursor contract, first-seen column ([#348](https://github.com/Danube-Labs/javv/issues/348)) ([a24e768](https://github.com/Danube-Labs/javv/commit/a24e768c55d919d1f25714050f294e56ef494f09))


### Bug Fixes

* **api:** cap hourly trend buckets at a month of span ([#346](https://github.com/Danube-Labs/javv/issues/346)) ([a562b1e](https://github.com/Danube-Labs/javv/commit/a562b1e49d93b43b403bd324368a030e1e9b20d0)), closes [#343](https://github.com/Danube-Labs/javv/issues/343)

## [0.3.8](https://github.com/Danube-Labs/javv/compare/v0.3.7...v0.3.8) (2026-07-11)


### Features

* **api:** severity split on the findings trend ([#333](https://github.com/Danube-Labs/javv/issues/333)) ([77801c6](https://github.com/Danube-Labs/javv/commit/77801c6a0788e265a5bf9bc854d638c5554e3c48))
* **ui:** m9c slice 1: the overview dashboard ([#332](https://github.com/Danube-Labs/javv/issues/332)) ([406dedf](https://github.com/Danube-Labs/javv/commit/406dedf866da65acf720da33ffcd6d9c4892cc14)), closes [#37](https://github.com/Danube-Labs/javv/issues/37)
* **ui:** M9c slice 2: the all-clusters fleet view ([#338](https://github.com/Danube-Labs/javv/issues/338)) ([bcf7485](https://github.com/Danube-Labs/javv/commit/bcf748510f02c41f4e019482cdfd5f15fe36f101))
* **ui:** M9c slice 3: running images + image detail on the committed inventory ([#339](https://github.com/Danube-Labs/javv/issues/339)) ([4312607](https://github.com/Danube-Labs/javv/commit/431260720b3ba48ed4587d91ad9e99fd840b4909))
* **ui:** overview 1b: severity lens, signal band, at-rest affordances ([#334](https://github.com/Danube-Labs/javv/issues/334)) ([486e2ae](https://github.com/Danube-Labs/javv/commit/486e2aef008e457ccf103f6137bee142773339c0)), closes [#37](https://github.com/Danube-Labs/javv/issues/37)
* **ui:** scan-ingest lens above the findings + images tables ([#340](https://github.com/Danube-Labs/javv/issues/340)) ([95eaa2f](https://github.com/Danube-Labs/javv/commit/95eaa2fdc75ca96300574c6344df96824b273b7a)), closes [#37](https://github.com/Danube-Labs/javv/issues/37)


### Bug Fixes

* **ui:** audit-343 wave: honest errors, restorable time range, semantics everywhere ([#344](https://github.com/Danube-Labs/javv/issues/344)) ([19d3dfb](https://github.com/Danube-Labs/javv/commit/19d3dfb7ec5cbc2d98845d82bbb2c96986bb52f3)), closes [#343](https://github.com/Danube-Labs/javv/issues/343)
* **ui:** freshness banner: urgency treatment, 24h times, durations, 10-min poll ([#330](https://github.com/Danube-Labs/javv/issues/330)) ([7e1c991](https://github.com/Danube-Labs/javv/commit/7e1c9910a2ef0c0e293eeb091211d62ef269756a))
* **ui:** overview + findings polish: cursor, donut links, palette, note, column diet ([#335](https://github.com/Danube-Labs/javv/issues/335)) ([ae706ce](https://github.com/Danube-Labs/javv/commit/ae706ce686ef16a15208ab8a25a5023659be697f))
* **ui:** system-default cursor truly global: universal rule + ratchet ([#337](https://github.com/Danube-Labs/javv/issues/337)) ([023f19b](https://github.com/Danube-Labs/javv/commit/023f19b7c7f4336820cc9a19e7463a9bc8f23b32)), closes [#37](https://github.com/Danube-Labs/javv/issues/37)

## [0.3.7](https://github.com/Danube-Labs/javv/compare/v0.3.6...v0.3.7) (2026-07-10)


### Features

* **ui:** collapsible icon-rail sidebar (226px ↔ 64px, Nuxt UI grammar) ([#320](https://github.com/Danube-Labs/javv/issues/320)) ([cff81a3](https://github.com/Danube-Labs/javv/commit/cff81a384d9250f40f89c7010566b822abdbe2a3)), closes [#319](https://github.com/Danube-Labs/javv/issues/319)
* **ui:** motion layer: open/close transitions baked into the kit ([#323](https://github.com/Danube-Labs/javv/issues/323)) ([fcd1552](https://github.com/Danube-Labs/javv/commit/fcd155226a99ff61b7764d8f191377d7f1d90cc6))
* **ui:** toast notifications: the app-wide confirmation channel ([#324](https://github.com/Danube-Labs/javv/issues/324)) ([8bfed97](https://github.com/Danube-Labs/javv/commit/8bfed97921b1794a12379d152b36129ddbf82ad9)), closes [#319](https://github.com/Danube-Labs/javv/issues/319)


### Bug Fixes

* **audit:** activity feed updates without a page reload ([#321](https://github.com/Danube-Labs/javv/issues/321)) ([ee51640](https://github.com/Danube-Labs/javv/commit/ee51640092123e72422705c0a0c136a78bb6bb78))

## [0.3.6](https://github.com/Danube-Labs/javv/compare/v0.3.5...v0.3.6) (2026-07-10)


### Features

* **dx:** agent design contract, style ratchet, /visual-test + /qa commands ([#285](https://github.com/Danube-Labs/javv/issues/285)) ([f8b2cfb](https://github.com/Danube-Labs/javv/commit/f8b2cfbd0bc4fab9d01fdc5d104a9dbf1990dbec)), closes [#284](https://github.com/Danube-Labs/javv/issues/284)
* **m9a:** app shell, login + must_change, banners, global time picker (slice 3) ([#289](https://github.com/Danube-Labs/javv/issues/289)) ([8c915ad](https://github.com/Danube-Labs/javv/commit/8c915ad35ce9b3473ad2b45f6bdb12af71766c1c))
* **m9a:** frontend scaffold, design tokens, style gates, fe logger (slice 1) ([#287](https://github.com/Danube-Labs/javv/issues/287)) ([59f6428](https://github.com/Danube-Labs/javv/commit/59f642823ccd6c66c28fa8a0688e306e658fd765))
* **m9a:** reusable filter module: one fields config drives rail + bar (slice 4) ([#290](https://github.com/Danube-Labs/javv/issues/290)) ([bfb3a95](https://github.com/Danube-Labs/javv/commit/bfb3a9501e18d2f40b2436e106eeafb2ef92104a))
* **m9a:** typed api client + i4/i7 contract gate (slice 2) ([#288](https://github.com/Danube-Labs/javv/issues/288)) ([55e70ac](https://github.com/Danube-Labs/javv/commit/55e70ac73aff21d9a9b2de80f6e927c0b662bb4c)), closes [#35](https://github.com/Danube-Labs/javv/issues/35)
* **m9b:** bulk triage, export dialog, metadata pack: slice 4 (bolt wrap) ([#309](https://github.com/Danube-Labs/javv/issues/309)) ([e115d18](https://github.com/Danube-Labs/javv/commit/e115d18d3b730d6b2ba8f4e0fc80b4773abab601))
* **m9b:** finding detail screen: per-scanner evidence, images affected, cve-click navigation (slice 2) ([#304](https://github.com/Danube-Labs/javv/issues/304)) ([c4eb6f0](https://github.com/Danube-Labs/javv/commit/c4eb6f0fc5a3ce1cf0b2f55f12c6d17b8dec6ea8))
* **m9b:** shared chip set + lazy findings grid (slice 1) ([#292](https://github.com/Danube-Labs/javv/issues/292)) ([ed40437](https://github.com/Danube-Labs/javv/commit/ed404379c39d109aebc9a528e067ecefb9f94ed2))
* **m9b:** triage panel: 6-state vex, risk-accept dialog, decisions card (slice 3) ([#305](https://github.com/Danube-Labs/javv/issues/305)) ([0af963f](https://github.com/Danube-Labs/javv/commit/0af963f773d332777e27b708e675b9fdc78f0a4b))
* prototype-fidelity time picker + columns menu on the findings grid ([#297](https://github.com/Danube-Labs/javv/issues/297)) ([aeb92ec](https://github.com/Danube-Labs/javv/commit/aeb92ec596582391ad646e30a021f41659c7f767)), closes [#296](https://github.com/Danube-Labs/javv/issues/296)
* switch ui font to hanken grotesk (operator a/b ruling) ([#295](https://github.com/Danube-Labs/javv/issues/295)) ([eb89282](https://github.com/Danube-Labs/javv/commit/eb89282dc905fefa97f439c78b9ad63b9600f138))
* **ui:** interaction feedback + spacing rhythm + surface elevation pass ([#307](https://github.com/Danube-Labs/javv/issues/307)) ([9b81c83](https://github.com/Danube-Labs/javv/commit/9b81c830ebaa9beabacd20b4ed25979a93c83340))


### Bug Fixes

* **m9b:** as_of reader rejects q explicitly; parity guard against ignored filters ([#310](https://github.com/Danube-Labs/javv/issues/310)) ([f6c5936](https://github.com/Danube-Labs/javv/commit/f6c5936ba8b76af3e3bd35d7f5803d7bd511d86c))
* **ui:** visible hover feedback on every control + unclipped segmented bars ([#314](https://github.com/Danube-Labs/javv/issues/314)) ([662c00c](https://github.com/Danube-Labs/javv/commit/662c00c528934635895abf2c6c509aa8b53757e7))
* wcag aa contrast for hint text, dark-chrome labels and teal text ([#294](https://github.com/Danube-Labs/javv/issues/294)) ([5aee72b](https://github.com/Danube-Labs/javv/commit/5aee72beabbba44bdd095d340dcf671b84256f39))

## [0.3.5](https://github.com/Danube-Labs/javv/compare/v0.3.4...v0.3.5) (2026-07-08)


### Features

* **274:** full-word canonical severity: severity_canonical query key + sla fix (slice 1) ([#277](https://github.com/Danube-Labs/javv/issues/277)) ([5a74dc8](https://github.com/Danube-Labs/javv/commit/5a74dc85074d1ca2f9293a5dee677c1bcd7030a6)), closes [#274](https://github.com/Danube-Labs/javv/issues/274)
* **274:** scanner full-word severities + count-column shim, smoke vocabulary pin (slice 2) ([#278](https://github.com/Danube-Labs/javv/issues/278)) ([7c8ffb8](https://github.com/Danube-Labs/javv/commit/7c8ffb8bd2f252267343f024e4e4dccbdd5c7bb9)), closes [#274](https://github.com/Danube-Labs/javv/issues/274)
* **m8e:** system-views store + create/list: the saved-views foundation (slice 1) ([#273](https://github.com/Danube-Labs/javv/issues/273)) ([050b23a](https://github.com/Danube-Labs/javv/commit/050b23ade6afd2e4aa6650eb157190528978716a)), closes [#242](https://github.com/Danube-Labs/javv/issues/242)
* **m8e:** views mutations: owner-or-admin, cas, and the deep-link round-trip (slice 2) ([#276](https://github.com/Danube-Labs/javv/issues/276)) ([b7e80da](https://github.com/Danube-Labs/javv/commit/b7e80dacf39b53e934f585dc42ba575fd7305198)), closes [#242](https://github.com/Danube-Labs/javv/issues/242)


### Bug Fixes

* **trends:** absolute window bounds: kill the createWeight now-datemath ci flake ([#279](https://github.com/Danube-Labs/javv/issues/279)) ([fd81951](https://github.com/Danube-Labs/javv/commit/fd81951dd9ccbd74fea691c7e641e9443576455e))

## [0.3.4](https://github.com/Danube-Labs/javv/compare/v0.3.3...v0.3.4) (2026-07-08)


### Features

* **m8c:** audit read + catalog-first scanner provenance (slice 1) ([#267](https://github.com/Danube-Labs/javv/issues/267)) ([b5d322b](https://github.com/Danube-Labs/javv/commit/b5d322b8fe53e745c9c675af385a50a9df459c1e)), closes [#240](https://github.com/Danube-Labs/javv/issues/240)
* **m8c:** running-images read + cluster registry: the m9-prep reads close (slice 2) ([#269](https://github.com/Danube-Labs/javv/issues/269)) ([#270](https://github.com/Danube-Labs/javv/issues/270)) ([73ef41b](https://github.com/Danube-Labs/javv/commit/73ef41b7deef44c23ce88a5bddc42de44609f8be)), closes [#240](https://github.com/Danube-Labs/javv/issues/240)
* **m8d:** ptype through every read surface: filter, facets, groups, as-of-t (slice 2) ([#272](https://github.com/Danube-Labs/javv/issues/272)) ([dea5136](https://github.com/Danube-Labs/javv/commit/dea5136bb51d47527c1490142618cdafe635ff30)), closes [#241](https://github.com/Danube-Labs/javv/issues/241)
* **m8d:** ptype through the write path: envelope v4 with a v3 acceptance window (slice 1) ([#271](https://github.com/Danube-Labs/javv/issues/271)) ([9ee1fea](https://github.com/Danube-Labs/javv/commit/9ee1fea89287d5152b423dbe92e3977bc5505b40)), closes [#241](https://github.com/Danube-Labs/javv/issues/241)

## [0.3.3](https://github.com/Danube-Labs/javv/compare/v0.3.2...v0.3.3) (2026-07-07)


### Features

* **m8a:** inventory commit manifest + cycle-end certification (slice 2) ([#256](https://github.com/Danube-Labs/javv/issues/256)) ([1ace495](https://github.com/Danube-Labs/javv/commit/1ace495a1867006a5f38b253d5beecf60bf58292)), closes [#33](https://github.com/Danube-Labs/javv/issues/33)
* **m8a:** per-scan occurrence snapshots appended in the d39 spine (slice 1) ([#254](https://github.com/Danube-Labs/javv/issues/254)) ([c2b16df](https://github.com/Danube-Labs/javv/commit/c2b16dfc1ceba6eeba6373198a711966defb7781)), closes [#33](https://github.com/Danube-Labs/javv/issues/33)
* **m8a:** rebuild-state scanner-presence arm + exact self-heal floor (slice 3) ([#258](https://github.com/Danube-Labs/javv/issues/258)) ([c27f36f](https://github.com/Danube-Labs/javv/commit/c27f36f6bd70619e14db24cebd8badd6d7e1b731))
* **m8b:** audit replay + decisions-active-at-t: the human dimension (slice 2) ([#264](https://github.com/Danube-Labs/javv/issues/264)) ([2a091ee](https://github.com/Danube-Labs/javv/commit/2a091eea9a75400035fac6caffe510e126d327a3))
* **m8b:** r-catalog point-in-time primitives (slice 1) ([#263](https://github.com/Danube-Labs/javv/issues/263)) ([36670d7](https://github.com/Danube-Labs/javv/commit/36670d742f38e95af3cebbefc056605463d4d7ab)), closes [#34](https://github.com/Danube-Labs/javv/issues/34)
* **m8b:** the as-of-t reader: findings page/facets/groups reconstructed (slice 3) ([#265](https://github.com/Danube-Labs/javv/issues/265)) ([29f735a](https://github.com/Danube-Labs/javv/commit/29f735a94e5afbc789c11e6150bc0c0c95e54d6f)), closes [#34](https://github.com/Danube-Labs/javv/issues/34)
* **m8b:** trends + contributors at t, reader registration, export unpark (slice 4) ([#266](https://github.com/Danube-Labs/javv/issues/266)) ([da961e8](https://github.com/Danube-Labs/javv/commit/da961e88b651ce02e8a7a98c50b6c66f10e9ad19))


### Bug Fixes

* **ci:** allow fs.read=.. in the scanner-images bake: buildx runner drift enforces entitlements ([#260](https://github.com/Danube-Labs/javv/issues/260)) ([7e2a0ec](https://github.com/Danube-Labs/javv/commit/7e2a0ec53caca24e84b0cfb6bafba3731128a98f))

## [0.3.2](https://github.com/Danube-Labs/javv/compare/v0.3.1...v0.3.2) (2026-07-07)


### Features

* **m7:** bulk_triage report kind: capability-gated, frozen at enqueue (slice 5) ([#252](https://github.com/Danube-Labs/javv/issues/252)) ([6c4c442](https://github.com/Danube-Labs/javv/commit/6c4c44227cf71d5bf0f41c7eeb7d79e8e562c907)), closes [#32](https://github.com/Danube-Labs/javv/issues/32)
* **m7:** drain worker, chunked results, signed download, notifications bell (slice 3) ([#248](https://github.com/Danube-Labs/javv/issues/248)) ([83ca734](https://github.com/Danube-Labs/javv/commit/83ca73491be849d5528e41472c8224b4d13254f0)), closes [#32](https://github.com/Danube-Labs/javv/issues/32)
* **m7:** occ claim + fenced lease for the report queue (slice 2) ([#246](https://github.com/Danube-Labs/javv/issues/246)) ([8a7d71b](https://github.com/Danube-Labs/javv/commit/8a7d71b36b9f0ce82fcf09a17713eb4c3663bf28)), closes [#32](https://github.com/Danube-Labs/javv/issues/32)
* **m7:** ttl + orphan sweep for the report queue (slice 4) ([#251](https://github.com/Danube-Labs/javv/issues/251)) ([b7b99d7](https://github.com/Danube-Labs/javv/commit/b7b99d7b53b1fddef3f6249fd28b928765be5b93)), closes [#32](https://github.com/Danube-Labs/javv/issues/32)


### Bug Fixes

* **ci:** serialize the store-exclusive admin demote race: it 401'd concurrent tests ([#250](https://github.com/Danube-Labs/javv/issues/250)) ([49ce86a](https://github.com/Danube-Labs/javv/commit/49ce86ae255fca9b0998b9aacb2815cf4c306bbf)), closes [#245](https://github.com/Danube-Labs/javv/issues/245)

## [0.3.1](https://github.com/Danube-Labs/javv/compare/v0.3.0...v0.3.1) (2026-07-07)


### Features

* expand /metrics: request histogram, os health, cas churn, limits, auth (audit [#220](https://github.com/Danube-Labs/javv/issues/220)) ([#229](https://github.com/Danube-Labs/javv/issues/229)) ([101c009](https://github.com/Danube-Labs/javv/commit/101c009848c076397a82ea6d1b560f787c19b04a)), closes [#66](https://github.com/Danube-Labs/javv/issues/66)
* **m6:** scanner-freshness read: get /api/v1/scanners/freshness (audit d-1, [#218](https://github.com/Danube-Labs/javv/issues/218)) ([#227](https://github.com/Danube-Labs/javv/issues/227)) ([1aab7a1](https://github.com/Danube-Labs/javv/commit/1aab7a1476f71f7b4958962c33887a4dc991366c)), closes [#35](https://github.com/Danube-Labs/javv/issues/35)
* **m7:** scheduled-export queue foundation: indexes + enqueue endpoint (slice 1, [#32](https://github.com/Danube-Labs/javv/issues/32)) ([#213](https://github.com/Danube-Labs/javv/issues/213)) ([a5d714d](https://github.com/Danube-Labs/javv/commit/a5d714d0d010a8b0d4cdd5fca7e4368640b8dffb))
* validate settings at boot: borked config crash-loops readably (audit [#219](https://github.com/Danube-Labs/javv/issues/219)) ([#228](https://github.com/Danube-Labs/javv/issues/228)) ([f0a44e4](https://github.com/Danube-Labs/javv/commit/f0a44e4a28cab6fb3b237d7ca723c16334fc6816)), closes [#66](https://github.com/Danube-Labs/javv/issues/66)

## [0.3.0](https://github.com/Danube-Labs/javv/compare/v0.2.16...v0.3.0) (2026-07-06)


### Features

* **m5c:** warn when reproject drains a conflict storm (audit [#186](https://github.com/Danube-Labs/javv/issues/186) nicety) ([#201](https://github.com/Danube-Labs/javv/issues/201)) ([ae0c17e](https://github.com/Danube-Labs/javv/commit/ae0c17e1aadbc1b80f18bdabf22dd9f481a7057e))


### Bug Fixes

* **m5c:** journal-first audit completeness on new write paths + last-admin race (audit [#188](https://github.com/Danube-Labs/javv/issues/188)) ([#204](https://github.com/Danube-Labs/javv/issues/204)) ([cba3987](https://github.com/Danube-Labs/javv/commit/cba3987cc4027760341bd6baccc98df604e37ebd))
* **m5c:** reproject_cve guarded RMW: drain conflicts, re-check ownership (audit [#186](https://github.com/Danube-Labs/javv/issues/186)) ([#197](https://github.com/Danube-Labs/javv/issues/197)) ([87bf402](https://github.com/Danube-Labs/javv/commit/87bf4028f7d378a28845e0ec60dd377e16c60bc3))
* **m5d:** exact paged-composite group clock, no sibling truncation (audit [#187](https://github.com/Danube-Labs/javv/issues/187)) ([#200](https://github.com/Danube-Labs/javv/issues/200)) ([dc1c728](https://github.com/Danube-Labs/javv/commit/dc1c728577b924d433c55622e9199c04b13fb3f6))
* **m6:** bound export/read-path DoS: bulk sync + export/PIT caps (audit [#189](https://github.com/Danube-Labs/javv/issues/189)) ([#206](https://github.com/Danube-Labs/javv/issues/206)) ([7ac2ff1](https://github.com/Danube-Labs/javv/commit/7ac2ff1e73cc379c9ed4fab50f56d6fdfb40e722))
* **m6:** contributors: count decision rows + page handling rows (audit [#190](https://github.com/Danube-Labs/javv/issues/190)) ([#207](https://github.com/Danube-Labs/javv/issues/207)) ([582125f](https://github.com/Danube-Labs/javv/commit/582125fc3a1f845b603b054b2e861867c93aac4f))
* **m6:** hardening & hygiene batch: reserved usernames, redaction, purl, docs (audit [#192](https://github.com/Danube-Labs/javv/issues/192)) ([#210](https://github.com/Danube-Labs/javv/issues/210)) ([048687f](https://github.com/Danube-Labs/javv/commit/048687f4480ed713d9b3664c03f5bd9f748068e2))
* **m6:** read-path robustness: cursor errors 4xx + drop read-side refresh (audit [#191](https://github.com/Danube-Labs/javv/issues/191)) ([#209](https://github.com/Danube-Labs/javv/issues/209)) ([1cfe3ee](https://github.com/Danube-Labs/javv/commit/1cfe3ee5fba3fddddd424160449fe01ee8223e89))


### Miscellaneous Chores

* cut the 0.3.0 minor release (audit wave) ([#211](https://github.com/Danube-Labs/javv/issues/211)) ([c8d3251](https://github.com/Danube-Labs/javv/commit/c8d325141d7244313befd13190c6d835c5f3deaa))

## [0.2.16](https://github.com/Danube-Labs/javv/compare/v0.2.15...v0.2.16) (2026-07-06)


### Bug Fixes

* **m5c/m6:** validate triage + decision vocabularies (audit [#185](https://github.com/Danube-Labs/javv/issues/185)) ([#195](https://github.com/Danube-Labs/javv/issues/195)) ([b371923](https://github.com/Danube-Labs/javv/commit/b3719238311cc34bdd067424be287b29f1408b17))

## [0.2.15](https://github.com/Danube-Labs/javv/compare/v0.2.14...v0.2.15) (2026-07-05)


### Features

* **m6:** csv + vex export and the as-of-t dispatcher seam (slices 5-7) ([#181](https://github.com/Danube-Labs/javv/issues/181)) ([f8393fa](https://github.com/Danube-Labs/javv/commit/f8393fa8c213f96bcb88cbe574b8080a5f18e7a5))

## [0.2.14](https://github.com/Danube-Labs/javv/compare/v0.2.13...v0.2.14) (2026-07-05)


### Features

* **logging:** structured per-request line: method/path/status/duration_ms fields ([#178](https://github.com/Danube-Labs/javv/issues/178)) ([215b684](https://github.com/Danube-Labs/javv/commit/215b684326ab4c37e200922548ff8c5d4c1cf374)), closes [#156](https://github.com/Danube-Labs/javv/issues/156)
* **m6:** contributors: audit-log leaderboard, ttr, sla-hit % (slice 4) ([#177](https://github.com/Danube-Labs/javv/issues/177)) ([70c6824](https://github.com/Danube-Labs/javv/commit/70c6824e2da40a29efe272985878e58683cf29d2)), closes [#31](https://github.com/Danube-Labs/javv/issues/31)

## [0.2.13](https://github.com/Danube-Labs/javv/compare/v0.2.12...v0.2.13) (2026-07-05)


### Features

* **m6:** trends: committed scans by cardinality(commit_key) + new/resolved series (slice 3) ([#175](https://github.com/Danube-Labs/javv/issues/175)) ([231eb34](https://github.com/Danube-Labs/javv/commit/231eb343f6b6b9f8162a94b2fc11cb99b494cf14)), closes [#31](https://github.com/Danube-Labs/javv/issues/31)

## [0.2.12](https://github.com/Danube-Labs/javv/compare/v0.2.11...v0.2.12) (2026-07-05)


### Features

* **m6:** faceted findings search: PIT cursor paging + overdue decoration (slice 1) ([#170](https://github.com/Danube-Labs/javv/issues/170)) ([c3ea427](https://github.com/Danube-Labs/javv/commit/c3ea4275e0c9177f6c927f1c17076e609334babc)), closes [#31](https://github.com/Danube-Labs/javv/issues/31)
* **m6:** scanner-faceted aggregations + composite group paging (slice 2) ([#172](https://github.com/Danube-Labs/javv/issues/172)) ([cf2793c](https://github.com/Danube-Labs/javv/commit/cf2793c0418ed3c3b24419e4e1cb82ef97394a1a))

## [0.2.11](https://github.com/Danube-Labs/javv/compare/v0.2.10...v0.2.11) (2026-07-05)


### Bug Fixes

* **m6:** ingest stamp conflict 500 + the [#117](https://github.com/Danube-Labs/javv/issues/117) refresh measurement bench ([#168](https://github.com/Danube-Labs/javv/issues/168)) ([9b0d75e](https://github.com/Danube-Labs/javv/commit/9b0d75ef4ed19bfafb86a924d56b7add39c40b14))

## [0.2.10](https://github.com/Danube-Labs/javv/compare/v0.2.9...v0.2.10) (2026-07-05)


### Features

* **m5d:** SLA/overdue + bulk triage + risk-accept approval list ([#165](https://github.com/Danube-Labs/javv/issues/165)) ([0f30705](https://github.com/Danube-Labs/javv/commit/0f3070525df9188fd6540a0ec2fdeba0f9d548b1))

## [0.2.9](https://github.com/Danube-Labs/javv/compare/v0.2.8...v0.2.9) (2026-07-05)


### Features

* **m5c:** decisions & projection: precedence ladder, D22 gate, reproject triggers, rebuild-state ([#163](https://github.com/Danube-Labs/javv/issues/163)) ([f3bb822](https://github.com/Danube-Labs/javv/commit/f3bb822acee8fed010f57c0ea2cd371c1d35a4a2))

## [0.2.8](https://github.com/Danube-Labs/javv/compare/v0.2.7...v0.2.8) (2026-07-05)


### Features

* **observability:** shared logging lib, log levels, OpenSearch touch visibility ([#159](https://github.com/Danube-Labs/javv/issues/159)) ([cdb1fce](https://github.com/Danube-Labs/javv/commit/cdb1fce3f32583542417e21e0f3231db21e5e42d))

## [0.2.7](https://github.com/Danube-Labs/javv/compare/v0.2.6...v0.2.7) (2026-07-05)


### Features

* **audit:** task d - admin user/role management (fr-18) ([#151](https://github.com/Danube-Labs/javv/issues/151)) ([7b0a8ea](https://github.com/Danube-Labs/javv/commit/7b0a8ea42551e7ca5e73c237bfb758909ab5a040)), closes [#141](https://github.com/Danube-Labs/javv/issues/141)


### Bug Fixes

* **audit:** task a - triage/audit correctness (m-1, m-2, m-3) ([#148](https://github.com/Danube-Labs/javv/issues/148)) ([960e117](https://github.com/Danube-Labs/javv/commit/960e1171224fc9f29696fe458837aea56b19e413)), closes [#138](https://github.com/Danube-Labs/javv/issues/138)
* **audit:** task c - auth hardening bundle ([#152](https://github.com/Danube-Labs/javv/issues/152)) ([2ac20d6](https://github.com/Danube-Labs/javv/commit/2ac20d607c573dd52cfd9f719def365ef7335b77)), closes [#140](https://github.com/Danube-Labs/javv/issues/140)
* **audit:** task e - token admin polish ([#153](https://github.com/Danube-Labs/javv/issues/153)) ([5b72c2c](https://github.com/Danube-Labs/javv/commit/5b72c2cca64805ff46e3b100dee64f67477fb680)), closes [#142](https://github.com/Danube-Labs/javv/issues/142)
* **audit:** task f - lifecycle/jobs robustness ([#154](https://github.com/Danube-Labs/javv/issues/154)) ([4fa71a1](https://github.com/Danube-Labs/javv/commit/4fa71a1c50990eacdc17182bd218c1a8bade8609)), closes [#143](https://github.com/Danube-Labs/javv/issues/143)

## [0.2.6](https://github.com/Danube-Labs/javv/compare/v0.2.5...v0.2.6) (2026-07-04)


### Features

* **m5b:** FR-7 state machine + the structured audit writer (slices 1–2) ([#133](https://github.com/Danube-Labs/javv/issues/133)) ([6f56ca7](https://github.com/Danube-Labs/javv/commit/6f56ca7d294046edeae078fd9145a031b068c4c4))
* **m5b:** triage service/route + decision lifecycle (slices 3–4) ([#136](https://github.com/Danube-Labs/javv/issues/136)) ([6b8516d](https://github.com/Danube-Labs/javv/commit/6b8516d7340fb080ebb03433a5b8b2167ceb0088))

## [0.2.5](https://github.com/Danube-Labs/javv/compare/v0.2.4...v0.2.5) (2026-07-04)


### Features

* **m5a:** auth foundation: argon2id passwords + server-side sessions (slices 1–2) ([#127](https://github.com/Danube-Labs/javv/issues/127)) ([dc0f79b](https://github.com/Danube-Labs/javv/commit/dc0f79b5b312d30d65eabe016d0be37d3ea71afb))
* **m5a:** login/logout + lockout + bootstrap admin + capability RBAC (slices 3–4) ([#129](https://github.com/Danube-Labs/javv/issues/129)) ([8334ceb](https://github.com/Danube-Labs/javv/commit/8334ceb5593cbcfc7c9a0b59832be6fa0d50e190))
* **m5a:** tenant chokepoint + standing RBAC/IDOR suite + token admin + auth auditing (slices 5–6) ([#130](https://github.com/Danube-Labs/javv/issues/130)) ([8a54f94](https://github.com/Danube-Labs/javv/commit/8a54f94c689413f285a0f868e103ff58eea67f53))

## [0.2.4](https://github.com/Danube-Labs/javv/compare/v0.2.3...v0.2.4) (2026-07-04)


### Features

* **m4:** scanner-disagreement flags: severity + count pair (D5a/D5b, slice 3) ([#124](https://github.com/Danube-Labs/javv/issues/124)) ([6dbdf7d](https://github.com/Danube-Labs/javv/commit/6dbdf7d392ca4a52505c1f9ad2e2588980c650a7)), closes [#26](https://github.com/Danube-Labs/javv/issues/26)
* **m4:** write aliases + lifecycle sweep: rollover & per-cluster retention (slices 1–2) ([#122](https://github.com/Danube-Labs/javv/issues/122)) ([4631eca](https://github.com/Danube-Labs/javv/commit/4631eca8a2774fe3306204c0942f2d34f85c17ab))

## [0.2.3](https://github.com/Danube-Labs/javv/compare/v0.2.2...v0.2.3) (2026-07-03)


### Features

* **m3:** backend-allocated scan_order: D45, slice 1 of M3 ([#103](https://github.com/Danube-Labs/javv/issues/103)) ([8719ac6](https://github.com/Danube-Labs/javv/commit/8719ac62a4b36e0fd1e201dacc44abaf4987b8c2)), closes [#25](https://github.com/Danube-Labs/javv/issues/25)
* **m3:** partial-doc merge: human triage survives rescans (D31, slice 2) ([#105](https://github.com/Danube-Labs/javv/issues/105)) ([0080150](https://github.com/Danube-Labs/javv/commit/00801503b3e030309834aa394aa26f6f0fc6223d)), closes [#25](https://github.com/Danube-Labs/javv/issues/25)
* **m3:** per-digest watermark CAS: the create+update guard (D40, slice 3) ([#106](https://github.com/Danube-Labs/javv/issues/106)) ([f5e217e](https://github.com/Danube-Labs/javv/commit/f5e217e76d79ddb4de30d0f167a7ff5ef293b08d)), closes [#25](https://github.com/Danube-Labs/javv/issues/25)
* **m3:** reconcile-on-commit: resolved CVEs leave the now grid (D37/D38, slice 5) ([#107](https://github.com/Danube-Labs/javv/issues/107)) ([a4e4bd5](https://github.com/Danube-Labs/javv/commit/a4e4bd56d13e4859d5bb58adf326ab63b47bb686)), closes [#25](https://github.com/Danube-Labs/javv/issues/25)
* **m3:** two-timer staleness sweep: flag data the scanner stopped refreshing (D20, slice 6) ([#108](https://github.com/Danube-Labs/javv/issues/108)) ([8972f2e](https://github.com/Danube-Labs/javv/commit/8972f2ef8e67b614182effa1a499255c8c70ce66))


### Bug Fixes

* **m3:** audit follow-ups (M-1/M-4, m-1/m-3/m-4/m-5/m-7) ([#119](https://github.com/Danube-Labs/javv/issues/119)) ([299a56f](https://github.com/Danube-Labs/javv/commit/299a56fb59c155bfd7f7f46ab6d9aa7bb2e5f552))

## [0.2.2](https://github.com/Danube-Labs/javv/compare/v0.2.1...v0.2.2) (2026-07-02)


### Features

* stamp effective_config on the envelope: schema v3 (D44/FR-25) ([#101](https://github.com/Danube-Labs/javv/issues/101)) ([9f8331c](https://github.com/Danube-Labs/javv/commit/9f8331cc544d1fc19e58de66f15d0288664408f8)), closes [#91](https://github.com/Danube-Labs/javv/issues/91)


### Bug Fixes

* **scanner:** stamp trivy vuln-DB provenance via a per-cycle version call ([#99](https://github.com/Danube-Labs/javv/issues/99)) ([5affa4a](https://github.com/Danube-Labs/javv/commit/5affa4a8fa01433011482c7a6d1c90db341172f4)), closes [#96](https://github.com/Danube-Labs/javv/issues/96)

## [0.2.1](https://github.com/Danube-Labs/javv/compare/v0.2.0...v0.2.1) (2026-07-02)


### Features

* M2 snapshot/restore: durability early ([#88](https://github.com/Danube-Labs/javv/issues/88)) ([cd110fe](https://github.com/Danube-Labs/javv/commit/cd110fefce7e4671d3915af5113582a7e4a7534e))
* **scanner:** env-configurable Trivy/Grype scan flags ([#91](https://github.com/Danube-Labs/javv/issues/91) phase 1) ([#92](https://github.com/Danube-Labs/javv/issues/92)) ([fa65374](https://github.com/Danube-Labs/javv/commit/fa653746a353112808e7c953ab11dead54e6df4e))
* UI-configurable scan scope via system-config ([#94](https://github.com/Danube-Labs/javv/issues/94), D43/FR-24) ([#95](https://github.com/Danube-Labs/javv/issues/95)) ([8c26032](https://github.com/Danube-Labs/javv/commit/8c26032b43847c43c74e119649231161e37e1140))

## [0.2.0](https://github.com/Danube-Labs/javv/compare/v0.1.2...v0.2.0) (2026-07-02)


### Features

* **backend:** hardened ingest endpoint + full-envelope contract (M1 slice 3) ([#83](https://github.com/Danube-Labs/javv/issues/83)) ([a5d9a5d](https://github.com/Danube-Labs/javv/commit/a5d9a5d988503608e99f1f530163fd33a6ca5da0)), closes [#23](https://github.com/Danube-Labs/javv/issues/23)
* **backend:** M1 skeleton: app factory, lifespan, health, error envelope ([#76](https://github.com/Danube-Labs/javv/issues/76)) ([4b1eb04](https://github.com/Danube-Labs/javv/commit/4b1eb045b2ad633d6c8cd6048b91010a9ac3e9fa)), closes [#23](https://github.com/Danube-Labs/javv/issues/23)
* **backend:** observability + CI OpenSearch service: M1 complete ([#85](https://github.com/Danube-Labs/javv/issues/85)) ([b97ffcf](https://github.com/Danube-Labs/javv/commit/b97ffcfd5221010beecb1316dd5d2fe841b1162d)), closes [#23](https://github.com/Danube-Labs/javv/issues/23)
* **backend:** versioned index bootstrap (M1 slice 2) ([#82](https://github.com/Danube-Labs/javv/issues/82)) ([ab15c79](https://github.com/Danube-Labs/javv/commit/ab15c7976abced99fb9669e42c407dbd65b7601b))
* wire scanner auth to the ingest endpoint + token-mint CLI (e2e proven) ([#84](https://github.com/Danube-Labs/javv/issues/84)) ([97ad07c](https://github.com/Danube-Labs/javv/commit/97ad07cad9ea529536f371a8164b5b633228cd72))

## [0.1.2](https://github.com/Danube-Labs/javv/compare/v0.1.1...v0.1.2) (2026-07-01)


### Features

* **scanner:** stamp observed topology on the envelope (schema v2) ([#77](https://github.com/Danube-Labs/javv/issues/77)) ([8a2db1b](https://github.com/Danube-Labs/javv/commit/8a2db1bebb31e96d3a9b520d1d090a74d933e59a)), closes [#23](https://github.com/Danube-Labs/javv/issues/23)

## [0.1.1](https://github.com/Danube-Labs/javv/compare/v0.1.0...v0.1.1) (2026-07-01)


### Bug Fixes

* **scanner:** isolate per-image scan failures + retrospective follow-ups ([#71](https://github.com/Danube-Labs/javv/issues/71)) ([44d5072](https://github.com/Danube-Labs/javv/commit/44d5072972db1743e7a6a0d276a417a22fdfde20))

## 0.1.0 (2026-06-30)


### Features

* M0 scanner package (discovery, adapters, normalize, envelope, push) ([#58](https://github.com/Danube-Labs/javv/issues/58)) ([3f41eaf](https://github.com/Danube-Labs/javv/commit/3f41eafdf42f11b679293b0bb2d1ed7be66ca425))
* M0b: scanner image publish + compatibility CI ([#63](https://github.com/Danube-Labs/javv/issues/63)) ([f4002cf](https://github.com/Danube-Labs/javv/commit/f4002cf710f89f49c5eb867b0d76386a86bee6d3))


### Bug Fixes

* correct tool-version probe (only kubectl/helm reject --version) ([#47](https://github.com/Danube-Labs/javv/issues/47)) ([baa6422](https://github.com/Danube-Labs/javv/commit/baa64227dc13488d1d0f13b989dd170c9f2ca603))
* setup-dev node install fails as root ($SUDO -E) ([cc34c17](https://github.com/Danube-Labs/javv/commit/cc34c17f6828c73fea263b8be7efc13264ceb897))
