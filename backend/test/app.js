// Only the Data API. Never load .env or connect to a configured application DB.
const express = require('express');
const mongoose = require('mongoose');
const {randomUUID} = require('node:crypto');
const app = express();
app.use(express.json());
app.use('/api/data', require('../routes/data'));

before(async () => {
  const port = process.env.MDE_TEST_MONGO_PORT;
  if (!port || !/^[1-9][0-9]{3,4}$/.test(port)) throw new Error('Provide disposable MDE_TEST_MONGO_PORT');
  const db = 'test_mde_' + randomUUID().replace(/-/g, '');
  await mongoose.connect('mongodb://127.0.0.1:' + port + '/' + db, {serverSelectionTimeoutMS: 5000});
});
after(async () => {
  if (mongoose.connection.readyState === 1) await mongoose.connection.dropDatabase();
  await mongoose.disconnect();
});
module.exports = app;
