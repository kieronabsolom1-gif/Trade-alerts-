// Use the same pipeline as dukascopy-node 1.52.0, inspecting hourly batches
// before processData tries to read the first candle of an empty month.
const { BufferFetcher, defaultConfig, normaliseDates, generateUrls,
        processData, formatOutput } = require('dukascopy-node');
const fs = require('node:fs');

function checkBatches(urls, batches) {
  const byUrl = new Map(batches.map(item => [item.url, item.buffer]));
  for (const url of urls) {
    const buffer = byUrl.get(url);
    if (!buffer) throw Error('Missing hourly response');
    const { timestamp, times } = JSON.parse(buffer.toString('utf8'));
    if (!Number.isFinite(timestamp) || !Array.isArray(times)) {
      throw Error('Invalid hourly response');
    }
    if (!times.length) {
      const from = new URL(url).searchParams.get('from');
      if (from && Number(from) === timestamp && url === urls.at(-1)) return false;
      throw Error('Empty historical month');
    }
  }
  return true;
}

async function download(instrument, from, to, output) {
  const config = { ...defaultConfig, instrument, timeframe: 'h1', priceType: 'bid',
                   volumes: false, format: 'csv', retryCount: 1 };
  const [startDate, endDate] = normaliseDates({
    ...config, startDate: new Date(from), endDate: new Date(to)
  });
  const urls = generateUrls({ ...config, startDate, endDate });
  const batches = await new BufferFetcher(config).fetch(urls);
  if (!checkBatches(urls, batches)) {
    console.error(instrument, 'has no hourly candles yet this month');
    process.exitCode = 75;
    return;
  }
  const processedData = processData({
    ...config, requestedTimeframe: 'h1', bufferObjects: batches
  }).filter(([ts]) => ts >= +startDate && ts < +endDate);
  if (!processedData.length) throw Error('No usable hourly history');
  fs.writeFileSync(output, formatOutput({ ...config, processedData }) + '\n');
}

module.exports = { checkBatches };
if (require.main === module) {
  download(...process.argv.slice(2)).catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
